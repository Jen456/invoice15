#!/bin/bash
# Repite los recorridos sobre la base recién sembrada. Para cada guion: detiene la vista previa, restaura la copia de la
# semilla, renueva el código desde la cabeza de la rama (y sus migraciones), arranca, ejecuta el guion y la detiene.
# Uso: recorrer.sh [todo|principal|sin-conexion]   (sin argumento, los dos)
# El código sale de la cabeza de /root/invoice15/wt-cierre-comercial; otro checkout: FPA_SRC=<carpeta> recorrer.sh …
set -uo pipefail
P=/root/invoice15/vista-previa-cierre; AQUI=$(cd "$(dirname "$0")" && pwd)
recorrer() {   # guion y carpeta de salida
    [ -f $P/runserver.pid ] && kill "$(cat $P/runserver.pid)" 2>/dev/null; sleep 1
    [ -f $P/db.semilla.sqlite3 ] || cp $P/db.sqlite3 $P/db.semilla.sqlite3
    cp $P/db.semilla.sqlite3 $P/db.sqlite3
    rm -rf "$2"; : > $P/runserver.log
    $AQUI/preparar.sh --codigo
    (cd /root/capturas && timeout 1200 nice -n 5 node "$1" "$2" 2>&1 | tail -80)
    echo "--- 500 en runserver.log:"; grep -cE '" 500 ' $P/runserver.log; grep -E 'Traceback|Error:' $P/runserver.log | sort | uniq -c | sort -rn | head -8
    kill "$(cat $P/runserver.pid)" 2>/dev/null; echo "vista previa detenida (127.0.0.1:8796)"
}
case "${1:-todo}" in
    principal) recorrer fpa-cierre-comercial.mjs $P/capturas ;;
    sin-conexion) recorrer fpa-cierre-sin-conexion.mjs $P/capturas-sin-conexion ;;
    *) recorrer fpa-cierre-comercial.mjs $P/capturas; recorrer fpa-cierre-sin-conexion.mjs $P/capturas-sin-conexion ;;
esac
