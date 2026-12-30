#!/bin/bash
# Vista previa local del checkout de «crear producto desde la cotización» (SQLite, datos ficticios, 127.0.0.1:8796).
# No toca el dominio ni la base real. Uso: previa_cot_producto.sh [checkout] | previa_cot_producto.sh --parar
set -euo pipefail
P=/root/invoice15/vista-previa-cot-producto; PY=/root/invoice15/dev/venv/bin/python; PUERTO=8796
pkill -f "manage.py [r]unserver 127.0.0.1:$PUERTO" || true
if [ "${1:-}" = "--parar" ]; then rm -rf "$P"; echo "vista previa detenida y borrada"; exit 0; fi
SRC=${1:-/root/invoice15/wt-cotizacion-producto}
rm -rf "$P"; mkdir -p "$P"
rsync -a --exclude .git --exclude __pycache__ --exclude staticfiles --exclude media --exclude db.sqlite3 --exclude .env "$SRC"/ "$P"/
cd "$P"
{ grep -vE "^(SECRET_KEY|DATABASE_URL|PAYPHONE_TOKEN|FPA_ARCHIVOS|FPA_FIRMAS|DEBUG)=" .env.ejemplo
  echo "SECRET_KEY=vista-previa-$(head -c 12 /dev/urandom | od -An -tx1 | tr -d ' \n')"
  echo "DATABASE_URL=sqlite:///$P/db.sqlite3"
  echo "DEBUG=True"; echo "PAYPHONE_TOKEN=solo-vista-previa-sin-cobro"
  echo "FPA_ARCHIVOS=$P/media"; echo "FPA_FIRMAS=$P/firmas"; } > .env
mkdir -p media firmas
$PY manage.py migrate -v 0
$PY manage.py createcachetable
$PY manage.py start_installation --admin-correo admin@example.com --archivo-credenciales "$P/admin.txt" > /dev/null
$PY manage.py insert_test_data --confirmar-datos-ficticios --propietario dueno.demo --archivo-credenciales "$P/dueno.txt" | tail -1
setsid nohup $PY manage.py runserver 127.0.0.1:$PUERTO > "$P/runserver.log" 2>&1 < /dev/null &
c=000; for i in $(seq 1 30); do c=$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:$PUERTO/login/ || true); [ "$c" = 200 ] && break; sleep 2; done
echo "runserver /login/: $c"
