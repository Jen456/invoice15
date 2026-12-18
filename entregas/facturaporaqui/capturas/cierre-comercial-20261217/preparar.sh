#!/bin/bash
# Vista previa local del cierre comercial (cabeza de fase/cierre-comercial) en 127.0.0.1:8796: SQLite, datos ficticios
# («DEMOSTRACIÓN S.A.», RUC 0990000000001), SRI simulado (sitecustomize.py), correo a la consola, sin red externa y con
# DEBUG=False (estáticos servidos por runserver --insecure). No toca producción, el dominio ni la base real.
# Uso: preparar.sh [--codigo]   (--codigo: renueva el código, aplica las migraciones que falten y reinicia, con la misma base; deja el PID en vista-previa-cierre/runserver.pid; detener: kill $(cat .../runserver.pid))
set -euo pipefail
P=/root/invoice15/vista-previa-cierre; PY=/root/invoice15/dev/venv/bin/python; PUERTO=8796
SRC=${FPA_SRC:-/root/invoice15/wt-cierre-comercial}; AQUI=$(cd "$(dirname "$0")" && pwd)
[ -f $P/runserver.pid ] && kill "$(cat $P/runserver.pid)" 2>/dev/null || true
arrancar() {
  cd $P/app
  setsid nohup nice -n 5 $PY manage.py runserver 127.0.0.1:$PUERTO --insecure --noreload >> $P/runserver.log 2>&1 < /dev/null &
  echo $! > $P/runserver.pid
  for i in $(seq 1 30); do c=$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:$PUERTO/login/ || true); [ "$c" = 200 ] && break; sleep 2; done
  echo "runserver /login/: $c (pid $(cat $P/runserver.pid), commit $(cut -c1-7 $P/commit.txt))"
}
export FPA_ENV_FILE=$P/local.env FPA_SRI_SIMULADO=$P/sri-simulado FPA_PREVIA=$P PYTHONPATH=$P/sitio
export HTTP_PROXY=http://127.0.0.1:9 HTTPS_PROXY=http://127.0.0.1:9 http_proxy=http://127.0.0.1:9 https_proxy=http://127.0.0.1:9
export NO_PROXY=localhost,127.0.0.1 no_proxy=localhost,127.0.0.1
if [ "${1:-}" = "--codigo" ]; then
  rm -rf $P/app; mkdir -p $P/app; git -C $SRC archive HEAD | tar -x -C $P/app; git -C $SRC rev-parse HEAD > $P/commit.txt
  (cd $P/app && nice -n 10 $PY manage.py migrate -v 0)   # base sembrada con un código más nuevo: solo las migraciones que falten
  sleep 1; arrancar; exit 0
fi
if [ -d $P ] && [ ! -f $P/.cierre-comercial ]; then mv $P $P-20261104; fi   # vista previa antigua (4/11): se conserva aparte
rm -rf $P; mkdir -p $P/app $P/media $P/firmas $P/sitio $P/sri-simulado; touch $P/.cierre-comercial
git -C $SRC archive HEAD | tar -x -C $P/app
git -C $SRC rev-parse HEAD > $P/commit.txt
cp $AQUI/sitecustomize.py $P/sitio/
cat > $P/local.env <<EOT
SECRET_KEY=vista-previa-$(openssl rand -hex 16)
DEBUG=False
ALLOWED_HOSTS=127.0.0.1,localhost
DATABASE_URL=sqlite:///$P/db.sqlite3
EMAIL_BACKEND=django.core.mail.backends.console.EmailBackend
FPA_ARCHIVOS=$P/media
FPA_FIRMAS=$P/firmas
FPA_STATIC_STORAGE=django.contrib.staticfiles.storage.StaticFilesStorage
SESSION_COOKIE_SECURE=False
CSRF_COOKIE_SECURE=False
FPA_CLAVES_CIFRADO=cHJ1ZWJhcy1hdXRvbWF0aWNhcy1zaW4tc2VjcmV0by0=
FPA_RUC_PROVEEDOR=0990000000001
PAYPHONE_TOKEN=solo-vista-previa-sin-cobro
PAYPHONE_STORE_ID=tienda-ficticia
FPA_COMPLEMENTO_CONTABLE_REVISION=0990000000001
FPA_NUMERACION_PILOTO=0990000000001
FPA_DISENO_FACTURA_PILOTO=0990000000001
FPA_CLIENTES_COMPARTIDOS=0990000000001
EOT
cd $P/app
nice -n 10 $PY manage.py migrate -v 0
$PY manage.py createcachetable
$PY manage.py start_installation --admin-correo admin@example.com --archivo-credenciales $P/admin.txt > /dev/null
$PY manage.py insert_test_data --confirmar-datos-ficticios --propietario dueno.demo --archivo-credenciales $P/dueno.txt | tail -1
nice -n 10 $PY manage.py shell < $AQUI/semilla.py 2>&1 | grep -v "objects imported\|RuntimeWarning\|warnings.warn" || true
arrancar
