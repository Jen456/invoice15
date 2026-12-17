#!/bin/bash
# FacturaPorAquí — prueba de restauración de un respaldo de respaldo-previo.sh: la base en una base temporal (los mismos
# pasos que restaurar.sh: createdb -O <rol dueño> + pg_restore --role) y los archivos privados en una carpeta
# temporal. Compara las filas por tabla con la base publicada y las huellas de los archivos; borra lo temporal al salir.
# Con dos roles (existe <entorno>.migraciones.env, de roles-bd.sh) restaura con el rol dueño, aplica los privilegios
# del rol de la aplicación y los comprueba: con alguna falta, la prueba falla.
#   bash probar-restauracion.sh <carpeta del respaldo> [entorno]
set -euo pipefail
D=${1:?carpeta del respaldo}
ENVF=/etc/facturaporaqui/${2:-pruebas}.env
read -r APPUSER PRODDB < <(set -a; . "$ENVF"; set +a; python3 -c 'import os; from urllib.parse import urlsplit; u = urlsplit(os.environ["DATABASE_URL"]); print(u.username, u.path.lstrip("/"))')
ENVF_MIGRACIONES="${ENVF%.env}.migraciones.env"
SQL_DIR="${FPA_SQL_DIR:-$(dirname "$0")/../sql}"
DUENO=$APPUSER
if [ -f "$ENVF_MIGRACIONES" ]; then
  DUENO=$(set -a; . "$ENVF_MIGRACIONES"; set +a; python3 -c 'import os; from urllib.parse import urlsplit; print(urlsplit(os.environ["FPA_DATABASE_URL_MIGRACIONES"]).username or "")')
  [ -n "$DUENO" ] || { echo "$ENVF_MIGRACIONES existe y no trae la URL del rol dueño"; exit 1; }
fi
TMPDB=fpa_restauracion_prueba
T=$(mktemp -d /tmp/fpa-restauracion.XXXXXX)
limpiar() { runuser -u postgres -- dropdb --if-exists "$TMPDB"; rm -rf "$T"; }
trap limpiar EXIT
runuser -u postgres -- dropdb --if-exists "$TMPDB"
runuser -u postgres -- createdb -O "$DUENO" "$TMPDB"
inicio=$(date +%s)
runuser -u postgres -- pg_restore --no-owner --no-privileges --role="$DUENO" --exit-on-error -d "$TMPDB" < "$D/base.dump"
echo "base restaurada en $(( $(date +%s) - inicio )) s (dueño $DUENO)"
if [ "$DUENO" != "$APPUSER" ]; then
  runuser -u postgres -- psql -X -q -v ON_ERROR_STOP=1 -v dueno="$DUENO" -v app="$APPUSER" -d "$TMPDB" < "$SQL_DIR/privilegios.sql"
  FALTAS=$(runuser -u postgres -- psql -X -At -q -v ON_ERROR_STOP=1 -v dueno="$DUENO" -v app="$APPUSER" -d "$TMPDB" < "$SQL_DIR/comprobar-privilegios.sql")
  if [ -n "$FALTAS" ]; then
    echo "FALLO: la base restaurada no queda con la separación de roles ($DUENO dueño, $APPUSER aplicación):"
    printf '%s\n' "$FALTAS" | sed 's/^/    /'; exit 1
  fi
  echo "privilegios de $APPUSER (aplicación) aplicados y comprobados en la base restaurada: 0 faltas"
fi
conteos() {  # filas por tabla de public; postgres es superusuario y no lo filtra la RLS
  runuser -u postgres -- psql -X -At -v ON_ERROR_STOP=1 -d "$1" <<'SQL'
select format('select %L, count(*) from public.%I', tablename, tablename) from pg_tables where schemaname = 'public' order by tablename \gexec
SQL
}
conteos "$TMPDB" > "$T/restaurada.txt"
conteos "$PRODDB" > "$T/publicada.txt"
echo "tablas: $(wc -l < "$T/restaurada.txt") restauradas, $(wc -l < "$T/publicada.txt") publicadas; filas restauradas: $(awk -F'|' '{s += $2} END {print s}' "$T/restaurada.txt")"
if diff -q "$T/restaurada.txt" "$T/publicada.txt" > /dev/null; then echo "conteos por tabla: IDÉNTICOS a la base publicada"
else echo "conteos distintos (lo escrito en la base publicada después del volcado):"; diff "$T/restaurada.txt" "$T/publicada.txt" | grep -E '^[<>]' | head -20; fi
runuser -u postgres -- psql -X -At -d "$TMPDB" -c "select 'ventas', count(*), max(id) from pos_sale union all select 'empresas', count(*), max(id) from pos_company union all select 'comprobantes recibidos', count(*), max(id) from pos_purchase"
mkdir "$T/archivos"
tar -C "$T/archivos" --numeric-owner -xpzf "$D/archivos-privados.tar.gz"
( cd "$T/archivos" && sha256sum --quiet --strict -c "$D/archivos.sha256" ) && echo "archivos privados: $(wc -l < "$D/archivos.sha256") restaurados con la misma huella"
echo "prueba de restauración: OK"
