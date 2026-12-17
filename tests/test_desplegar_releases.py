"""deploy/scripts/desplegar.sh: una versión que no queda activa no se queda en releases/ (MIGRACIONES-FASE-CONTABLE.md,
plan de recuperación del bloque 1, puntos 1 y 3).

Cuando `migrate` falla (contabilidad 0009 agota sus intentos, por diseño) o la versión nueva no pasa la salud y el
script vuelve a la anterior, `desplegar.sh` sale con 1. Antes, la carpeta de esa versión se quedaba en releases/:
`--revertir`, que elige por fecha la más reciente que no es `current`, activaba la fallida (en el ensayo con 0009, el
mismo 6b7ccbf) y, repetido, alternaba entre las dos carpetas de 6b7ccbf sin volver nunca a la publicada; y la limpieza
(se conservan 5) las contaba, así que unas cuantas fallidas bastaban para borrar la versión anterior.

Se copia el script real a tmp_path y solo se cambian sus rutas fijas (BASE, ENVF y RESPALDOS; además CRED_DIR, para
que la primera instalación no escriba en la carpeta real de credenciales, y UV, para que no se instalen dependencias).
Las órdenes que tocarían el sistema (systemctl, journalctl, curl, pg_dump, runuser, chown, install con dueño, sleep y
la fecha que nombra cada carpeta) van simuladas en PATH; el `manage.py` de cada versión es un guion que falla en `migrate`
mientras exista `migrate-falla`, como 0009 con `user_user` retenido. La salud es propiedad del código: la versión cuyo
commit trae `salud-falla` responde 500 a /login/.

C2E-3 (cierre del corte 1 del bloque 2): `migrate` va con `lock_timeout=5s` y se repite, hasta 3 intentos, solo si acaba
por lock_timeout (55P03) o por un interbloqueo (40P01). Las marcas `migrate-bloqueo-luego-bien` (falla la primera vez),
`migrate-bloqueo-siempre` y `migrate-otro-error` hacen que el `manage.py` simulado imprima la salida de un `migrate`
real cortado (Django 5.2 con psycopg 3 y PostgreSQL 16, recortada a sus primeros marcos): la del archivo de la marca.

Roles de la base (C2E-4, deploy/scripts/roles-bd.sh): si junto al .env existe `<entorno>.migraciones.env` con la URL del
rol dueño, `migrate` y `createcachetable` van con ese rol y todo lo demás con el `DATABASE_URL` del .env (el rol de la
aplicación); después, como postgres, se aplican y se comprueban los privilegios (deploy/sql) y con alguna falta la versión
no se activa. Sin ese archivo, o si nombra al mismo rol, todo va con un solo rol como antes. El `manage.py` y el `pg_dump`
simulados anotan el rol de la URL con que corren; `psql` está simulado (anota qué .sql recibe y con qué argumentos, falla
con `privilegios-falla` y devuelve las faltas de `privilegios-faltas`) y `runuser` anota el usuario y su línea de órdenes.

Vueltas (17/11/2026; REV-P0-2 de la entrega del recorrido contable): al volver a otra versión (salud fallida o
--revertir), antes del reinicio, la versión de destino vuelve a recoger los estáticos (STATIC_ROOT es una sola carpeta:
sin eso, la vuelta de f2f4e92 servía el JavaScript nuevo y rompía la venta y la proforma) y, si el código que se deja trae
`contabilidad 0018` (los módulos del recorrido en el menú) y el de destino no, 0018 se deshace con el código que la trae.
El `manage.py` simulado aplica 0018 en `migrate` si su versión trae el archivo (marca `aplicada-0018`), la muestra en
`showmigrations` y la deshace con `migrate contabilidad 0017_funciones_libro_search_path`; `collectstatic` deja en
STATIC_ROOT la REVISION de quien los recogió. Cada orden de manage.py y cada reinicio quedan, en orden, en `sim/orden`. El
entorno de cada versión se crea con `UV_LINK_MODE=copy` (17/11: enlaces duros desde la caché de uv dejaron el .venv
publicado en root:root 640): el `uv` simulado anota con qué modo lo llamaron y falla en `pip` con `uv-falla`.

0018 sigue al código que queda atendiendo (REV-INTEG-1 a 3, 18/11/2026): un despliegue de una versión con 0018 que sale
sin activarse (un fallo después de migrate o una señal) o no pasa la salud la deshace si la versión que sigue atendiendo
no la trae, la haya aplicado él o no, y la que sigue atendiendo recoge otra vez sus estáticos si la nueva ya había recogido
los suyos; --revertir la vuelve a aplicar al ir a una versión que la trae desde una que no. Marcas del `manage.py`
simulado: `falla-<orden>` (check, createcachetable, claves_firma…) hace fallar esa orden; `falla-tras-0018`, un `migrate`
que falla después de aplicar 0018 (en el plan desde lo publicado van detrás tenancy 0014 a 0016 y el post_migrate);
`sin-0017`, una base a la que le falta también 0017; y `migrate contabilidad 0018_modulos_del_recorrido` la aplica."""
import os
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
SCRIPT = RAIZ / 'deploy' / 'scripts' / 'desplegar.sh'
# Roles de la base y contraseñas ficticias de las pruebas con dos roles
ROL_APP, ROL_DUENO = 'facturas_app', 'facturas'
CLAVE_APP, CLAVE_DUENO = 'clave-ficticia-de-la-app', 'clave-ficticia-del-dueno'

pytestmark = [
    pytest.mark.skipif(shutil.which('bash') is None or shutil.which('git') is None, reason='Hacen falta bash y git'),
    pytest.mark.skipif(not sys.platform.startswith('linux'), reason='desplegar.sh usa GNU coreutils (mv -T, readlink)'),
]

# Las únicas líneas del script que cambian: sus rutas fijas.
RUTAS = {
    'BASE=/opt/facturaporaqui/$ENTORNO': 'BASE={raiz}/instalacion/$ENTORNO',
    'ENVF=/etc/facturaporaqui/$ENTORNO.env': 'ENVF={raiz}/config/$ENTORNO.env',
    'RESPALDOS=/home/$USUARIO/datos/$ENTORNO/respaldos': 'RESPALDOS={raiz}/respaldos/$ENTORNO',
    'CRED_DIR=/root/invoice15/credenciales': 'CRED_DIR={raiz}/credenciales',
    'UV=/root/.local/bin/uv': 'UV={raiz}/bin/uv',
}

MENU_0018 = 'core/contabilidad/migrations/0018_modulos_del_recorrido.py'
VUELTA_0018 = 'migrate contabilidad 0017_funciones_libro_search_path --noinput'
COLLECTSTATIC = 'collectstatic --noinput --clear -v 0'

SIMULADAS = {
    # systemctl restart: «arranca» la versión a la que apunta current (y lo anota en el orden de los pasos)
    'systemctl': 'if [ "$1" = restart ]; then readlink -f "$SIM_BASE/current" > "$SIM/ejecutando"\n'
                 '  echo "restart $(cat "$SIM_BASE/current/REVISION")" >> "$SIM/orden"; fi\nexit 0',
    'journalctl': 'exit 0',
    'sleep': 'echo "$*" >> "$SIM/pausas"\nexit 0',
    'chown': 'exit 0',
    # /login/ responde 200 salvo que el código de la versión que se ejecuta traiga salud-falla
    'curl': 'v=$(cat "$SIM/ejecutando" 2>/dev/null || true)\n'
            'if [ -n "$v" ] && [ ! -e "$v/salud-falla" ]; then printf 200; else printf 500; fi',
    # el último argumento es la URL: anota su rol
    'pg_dump': 'for a; do case "$a" in --file=*) echo volcado > "${a#--file=}";; esac; done\n'
               'u=${@: -1}; u=${u#*://}; echo "rol pg_dump=${u%%[:@/]*}" >> "$SIM/registro"',
    # anota el usuario y la línea de órdenes (lo que vería cualquiera en la lista de procesos)
    'runuser': 'if [ "$1" = -u ]; then echo "$2 :: $*" >> "$SIM/runuser"; shift 2; fi\n[ "$1" = -- ] && shift\nexec "$@"',
    # los .sql llegan por la entrada estándar: anota cuál y con qué argumentos; la comprobación devuelve las faltas
    'psql': 'sql=$(cat)\n'
            'case "$sql" in *"comprobar-privilegios.sql:"*) cual=comprobar;; *"privilegios.sql:"*) cual=privilegios;; *) cual=otro;; esac\n'
            'echo "psql $cual: $*" >> "$SIM/registro"\n'
            'if [ "$cual" = privilegios ] && [ -e "$SIM/privilegios-falla" ]; then\n'
            '  echo "psql:<stdin>:31: ERROR:  canceling statement due to lock timeout" >&2; exit 3\nfi\n'
            'if [ "$cual" = comprobar ] && [ -e "$SIM/privilegios-faltas" ]; then cat "$SIM/privilegios-faltas"; fi\nexit 0',
    'install': 'args=()\nwhile [ $# -gt 0 ]; do case "$1" in -o|-g) shift 2;; *) args+=("$1"); shift;; esac; done\n'
               'exec {install} "${{args[@]}}"',
    # la fecha que nombra cada carpeta avanza un segundo por despliegue; las demás, la real
    'date': 'if [ "$1" = "+%Y%m%d-%H%M%S" ]; then\n'
            '  n=$(( $(cat "$SIM/reloj" 2>/dev/null || echo 0) + 1 )); echo "$n" > "$SIM/reloj"\n'
            '  printf "20261115-%06d\\n" "$n"\nelse exec {date} "$@"; fi',
    # uv venv … <carpeta>: su bin/python es el manage.py simulado; uv pip sync: nada (con uv-falla, deja el entorno a
    # medias y falla). Anota con qué UV_LINK_MODE lo llamaron.
    'uv': 'echo "uv $1 UV_LINK_MODE=${UV_LINK_MODE-}" >> "$SIM/uv"\n'
          'if [ "$1" = venv ]; then d="${@: -1}"; mkdir -p "$d/bin"; cp "$SIM/python" "$d/bin/python"; fi\n'
          'if [ "$1" = pip ] && [ -e "$SIM/uv-falla" ]; then\n'
          '  mkdir -p "$VIRTUAL_ENV/lib/python3.12/site-packages/a-medias"; echo "error: simulado" >&2; exit 2\nfi\n'
          'exit 0',
}

# Salida de `migrate` cortado: «  Applying …» por la salida normal y, en la misma línea, la traza encadenada por la de
# errores, como la imprime Python al salir de manage.py. Cada excepción de la cadena es un argumento (con sus líneas de
# DETAIL o HINT); la primera es la de la base y cada una es causa directa de la siguiente.
TRAZA = r'''cortado() {
  local migracion="$1" primera=1 excepcion; shift
  printf '  Applying %s...' "$migracion"
  for excepcion; do
    [ -n "$primera" ] || printf '\nThe above exception was the direct cause of the following exception:\n\n' >&2
    primera=
    printf 'Traceback (most recent call last):\n  File "%s", line 103, in _execute\n' \
      "$PWD/.venv/lib/python3.12/site-packages/django/db/backends/utils.py" >&2
    printf '    return self.cursor.execute(sql)\n           ^^^^^^^^^^^^^^^^^^^^^^^^\n%s\n' "$excepcion" >&2
  done
}
error_de_migrate() {
  local lock='canceling statement due to lock timeout'
  local deadlock='deadlock detected
DETAIL:  Process 3004752 waits for AccessExclusiveLock on relation 1977162 of database 1970226; blocked by process 3004.
Process 3004 waits for AccessExclusiveLock on relation 1977159 of database 1970226; blocked by process 3004752.
HINT:  See server log for query details.'
  local statement='canceling statement due to statement timeout'
  case "$1" in
    LockNotAvailable) cortado contabilidad.0010_clases_de_cuenta "psycopg.errors.LockNotAvailable: $lock" \
                        "django.db.utils.OperationalError: $lock" ;;
    DeadlockDetected) cortado contabilidad.0011_libro_diario "psycopg.errors.DeadlockDetected: $deadlock" \
                        "django.db.utils.OperationalError: $deadlock" ;;
    statement_timeout) cortado contabilidad.0012_apertura "psycopg.errors.QueryCanceled: $statement" \
                         "django.db.utils.OperationalError: $statement" ;;
    0009) cortado contabilidad.0009_anular_autores_en_la_base "psycopg.errors.LockNotAvailable: $lock" \
            "django.db.utils.OperationalError: $lock" \
            "RuntimeError: contabilidad 0009: en 8 intentos de 1 s no se consiguió el bloqueo de user_user, que retiene\
 otra transacción. No se cambió nada: repite \`migrate\` (o el despliegue), mejor con poco tráfico." ;;
    *) exit 3 ;;
  esac
  exit 1
}
'''

PYTHON = '''#!/bin/bash
[ "$1" = manage.py ] || exit 2
shift
echo "$(basename "$PWD") $*" >> "$SIM/registro"
echo "$(cat REVISION) $*" >> "$SIM/orden"
u=${DATABASE_URL#*://}; echo "rol $1=${u%%[:@/]*}" >> "$SIM/registro"   # el rol de la base con que corre esta orden
if [ -n "${FPA_URL_DUENO+x}" ] || [ -n "${FPA_DATABASE_URL_MIGRACIONES+x}" ]; then
  echo "la URL del dueño llega a $1 con otro nombre" >> "$SIM/registro"
fi
''' + TRAZA + '''[ -e "$SIM/falla-$1" ] && { echo "simulado: $1 falla" >&2; exit 1; }   # check, createcachetable, claves_firma…
case "$1" in
  showmigrations) echo contabilidad
                  [ -e "$SIM/sin-0017" ] && echo " [ ] 0017_funciones_libro_search_path" || echo " [X] 0017_funciones_libro_search_path"
                  [ -e "$SIM/aplicada-0018" ] && echo " [X] 0018_modulos_del_recorrido" || echo " [ ] 0018_modulos_del_recorrido"
                  [ -e "$SIM/showmigrations-falla" ] && exit 1 ;;
  collectstatic) cat REVISION > "$STATIC_ROOT/REVISION"
                 [ "$(cat "$SIM/collectstatic-falla" 2>/dev/null)" = "$(cat REVISION)" ] && exit 1 ;;
  migrate) if [ "${2:-}" = contabilidad ]; then   # migrate contabilidad <destino>: la vuelta de 0018 (a 0017) o aplicarla
             if [ "${3:-}" = 0017_funciones_libro_search_path ]; then echo "vuelta con PGOPTIONS=$PGOPTIONS" >> "$SIM/registro"
             else echo "migrate contabilidad ${3:-} con PGOPTIONS=$PGOPTIONS" >> "$SIM/registro"; fi
             # con vuelta-0018-falla, todo migrate contabilidad <destino> se corta (un bloqueo)
             [ -e "$SIM/vuelta-0018-falla" ] && { echo "simulado: migrate contabilidad ${3:-} no consiguió el bloqueo" >&2; exit 1; }
             [ "${3:-}" = 0017_funciones_libro_search_path ] && rm -f "$SIM/aplicada-0018"
             [ "${3:-}" = 0018_modulos_del_recorrido ] && touch "$SIM/aplicada-0018"
             exit 0
           fi
           echo "migrate con PGOPTIONS=$PGOPTIONS" >> "$SIM/registro"
           if [ -e "$SIM/migrate-bloqueo-luego-bien" ] && [ ! -e "$SIM/migrate-bloqueo-hecho" ]; then
             touch "$SIM/migrate-bloqueo-hecho"; error_de_migrate "$(cat "$SIM/migrate-bloqueo-luego-bien")"
           fi
           [ -e "$SIM/migrate-bloqueo-siempre" ] && error_de_migrate "$(cat "$SIM/migrate-bloqueo-siempre")"
           [ -e "$SIM/migrate-otro-error" ] && error_de_migrate "$(cat "$SIM/migrate-otro-error")"
           if [ -e "$SIM/migrate-lento" ]; then
             echo "migrate empieza" >> "$SIM/registro"; /bin/sleep 2; echo "migrate termina" >> "$SIM/registro"
             [ -d "$PWD" ] && echo "su carpeta sigue" >> "$SIM/registro"
           fi
           if [ -e "$SIM/migrate-ocupa" ]; then
             (exec /bin/sleep 30) &   # un proceso que se queda trabajando dentro de la carpeta de la versión
             echo $! > "$SIM/ocupante"
           fi
           if [ -e "$SIM/migrate-falla" ]; then
             echo "RuntimeError: contabilidad 0009: no se consiguió el bloqueo de user_user (simulado)" >&2
             exit 1
           fi
           [ -e core/contabilidad/migrations/0018_modulos_del_recorrido.py ] && touch "$SIM/aplicada-0018"
           # un fallo después de 0018: tenancy 0014 a 0016 van detrás en el plan desde lo publicado, y el post_migrate
           [ -e "$SIM/falla-tras-0018" ] && { echo "RuntimeError: tenancy 0016 (simulado, después de 0018)" >&2; exit 1; } ;;
  start_installation) while [ $# -gt 0 ]; do [ "$1" = --archivo-credenciales ] && echo simulado > "$2"; shift; done ;;
esac
exit 0
'''


def ejecutable(ruta, texto):
    ruta.write_text(texto)
    ruta.chmod(ruta.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


class Entorno:
    """Un entorno «pruebas» completo en tmp_path: repositorio con siete versiones (tres con contabilidad 0018),
    desplegar.sh con sus rutas y las órdenes simuladas."""

    def __init__(self, raiz, script=SCRIPT):
        self.raiz = raiz
        self.base = raiz / 'instalacion' / 'pruebas'
        self.sim = raiz / 'sim'
        for carpeta in ('bin', 'config', 'sim', 'static', 'repo', 'tmp', 'instalacion', 'deploy', 'deploy/scripts'):
            (raiz / carpeta).mkdir(exist_ok=True)
        shutil.copytree(script.parent.parent / 'sql', raiz / 'deploy' / 'sql')   # el script los busca en ../sql
        reales = {'install': shutil.which('install'), 'date': shutil.which('date')}
        for nombre, cuerpo in SIMULADAS.items():
            cuerpo = cuerpo.format(**reales) if nombre in reales else cuerpo
            ejecutable(raiz / 'bin' / nombre, f'#!/bin/bash\n{cuerpo}\n')
        ejecutable(self.sim / 'python', PYTHON)
        (raiz / 'config' / 'pruebas.env').write_text(
            f'FPA_PUERTO=8999\nALLOWED_HOSTS=pruebas.example.test\nDATABASE_URL=postgresql://simulada/simulada\n'
            f'STATIC_ROOT={raiz}/static\n')

        texto = script.read_text()
        for original, nueva in RUTAS.items():
            assert texto.count(f'\n{original}\n') == 1, original
            texto = texto.replace(f'\n{original}\n', f'\n{nueva.format(raiz=raiz)}\n')
        resto = texto.replace(str(raiz), '<tmp>')
        assert '/opt/' not in resto and '/etc/' not in resto and '/home/' not in resto
        assert [linea for linea in resto.splitlines() if '/root/' in linea and not linea.startswith('#')] == [
            'REPO="${FPA_REPO:-/root/invoice15/src}"', 'STATIC_LIB="${FPA_STATIC_LIB:-/root/invoice15/static-lib}"']
        self.script = raiz / 'deploy' / 'scripts' / 'desplegar.sh'
        self.script.write_text(texto)

        self.env = {
            'PATH': f'{raiz}/bin:{os.environ.get("PATH", "/usr/bin:/bin")}', 'HOME': str(raiz), 'LC_ALL': 'C',
            'TMPDIR': str(raiz / 'tmp'), 'SIM': str(self.sim), 'SIM_BASE': str(self.base),
            'FPA_REPO': str(raiz / 'repo'), 'FPA_STATIC_LIB': str(raiz / 'sin-static-lib'),
            'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': '/dev/null',
        }
        self.commits = {}
        self.git('init', '-q')
        for nombre, archivos in (('anterior', {}), ('publicada', {}), ('nueva', {}), ('sin-salud', {'salud-falla': ''}),
                                 ('recorrido', {MENU_0018: ''}), ('recorrido-sin-salud', {MENU_0018: '', 'salud-falla': ''}),
                                 ('recorrido-2', {MENU_0018: ''})):
            for archivo, contenido in {'requirements/base.txt': f'# {nombre}\n', 'manage.py': '', **archivos}.items():
                (raiz / 'repo' / archivo).parent.mkdir(parents=True, exist_ok=True)
                (raiz / 'repo' / archivo).write_text(contenido)
            self.git('add', '-A')
            self.git('-c', 'user.name=Pruebas', '-c', 'user.email=pruebas@example.test', '-c', 'commit.gpgsign=false',
                     'commit', '-q', '-m', nombre)
            self.commits[nombre] = self.git('rev-parse', 'HEAD').strip()
            for archivo in archivos:   # cada versión lleva solo lo suyo
                (raiz / 'repo' / archivo).unlink()

    def git(self, *args):
        return subprocess.run(['git', '-C', str(self.raiz / 'repo'), *args], env=self.env, check=True,
                              capture_output=True, text=True).stdout

    def desplegar(self, *args):
        time.sleep(0.05)   # carpetas con fechas de modificación distintas: --revertir y la limpieza ordenan por ellas
        hecho = subprocess.run(['bash', str(self.script), 'pruebas', *args], env=self.env, capture_output=True,
                               text=True, timeout=120)
        hecho.salida = hecho.stdout + hecho.stderr
        return hecho

    def migrate_falla(self, falla):
        marca = self.sim / 'migrate-falla'
        marca.touch() if falla else marca.unlink(missing_ok=True)

    def releases(self):
        """Commit de cada carpeta de releases/, por nombre (que es por orden de despliegue)."""
        carpeta = self.base / 'releases'
        return [self.version(r) for r in sorted(carpeta.iterdir()) if not r.name.startswith('.')] if carpeta.exists() else []

    def version(self, carpeta):
        revision = (Path(carpeta) / 'REVISION').read_text().strip()
        return next(nombre for nombre, commit in self.commits.items() if commit == revision)

    @property
    def activa(self):
        return self.version(os.path.realpath(self.base / 'current'))

    @property
    def ejecutando(self):
        return self.version((self.sim / 'ejecutando').read_text().strip())

    def migrates(self):
        """El PGOPTIONS de cada `migrate` simulado, en orden, de todos los despliegues de la prueba."""
        registro = self.sim / 'registro'
        lineas = registro.read_text().splitlines() if registro.exists() else []
        return [linea.split('=', 1)[1] for linea in lineas if linea.startswith('migrate con PGOPTIONS=')]

    def vueltas(self):
        """El PGOPTIONS de cada vuelta de contabilidad 0018 (migrate contabilidad 0017…), en orden."""
        return [linea.split('=', 1)[1] for linea in self.lineas() if linea.startswith('vuelta con PGOPTIONS=')]

    def aplicaciones_0018(self):
        """El PGOPTIONS de cada `migrate contabilidad 0018_modulos_del_recorrido` (--revertir la vuelve a aplicar)."""
        prefijo = 'migrate contabilidad 0018_modulos_del_recorrido con PGOPTIONS='
        return [linea[len(prefijo):] for linea in self.lineas() if linea.startswith(prefijo)]

    def orden(self, desde=0):
        """Órdenes de manage.py («<versión> <orden>») y reinicios («restart <versión>»), en orden, desde la marca."""
        nombres = {commit: nombre for nombre, commit in self.commits.items()}
        pasos = []
        for linea in self.lineas('orden')[desde:]:
            primera, resto = linea.split(' ', 1)
            pasos.append(f'restart {nombres[resto]}' if primera == 'restart' else f'{nombres[primera]} {resto}')
        return pasos

    @property
    def aplicada_0018(self):
        return (self.sim / 'aplicada-0018').exists()

    @property
    def estaticos(self):
        """La versión que recogió por última vez los estáticos (STATIC_ROOT, {raiz}/static, es uno para todas)."""
        return self.version(self.raiz / 'static')   # collectstatic deja allí la REVISION de quien los recoge

    def pausas(self):
        pausas = self.sim / 'pausas'
        return pausas.read_text().split() if pausas.exists() else []

    def dos_roles(self, app=ROL_APP, dueno=ROL_DUENO, base='base_sim', comilla=''):
        """Como deja el entorno roles-bd.sh: el .env con la URL del rol de la aplicación y, aparte, la del dueño."""
        env = self.raiz / 'config' / 'pruebas.env'
        env.write_text(env.read_text().replace('DATABASE_URL=postgresql://simulada/simulada',
                                               f'DATABASE_URL=postgresql://{app}:{CLAVE_APP}@127.0.0.1:5432/base_sim'))
        self.migraciones = self.raiz / 'config' / 'pruebas.migraciones.env'
        self.migraciones.write_text(
            f'FPA_DATABASE_URL_MIGRACIONES={comilla}postgresql://{dueno}:{CLAVE_DUENO}@127.0.0.1:5432/{base}{comilla}\n')

    def lineas(self, archivo='registro'):
        ruta = self.sim / archivo
        return ruta.read_text().splitlines() if ruta.exists() else []

    def marca(self):
        """Cuántas líneas lleva el registro: lo que venga después es del despliegue siguiente."""
        return len(self.lineas())

    def roles(self, desde=0):
        """El rol de la base con que corrió cada orden de manage.py (y pg_dump) desde la marca: {orden: {roles}}."""
        roles = {}
        for linea in self.lineas()[desde:]:
            if linea.startswith('rol '):
                orden, rol = linea[4:].split('=', 1)
                roles.setdefault(orden, set()).add(rol)
        return roles

    def pasos(self, desde=0):
        """Órdenes de manage.py y .sql de psql desde la marca, en orden."""
        pasos = []
        for linea in self.lineas()[desde:]:
            if linea.startswith('rol ') and not linea.startswith('rol pg_dump='):
                pasos.append(linea[4:].split('=', 1)[0])
            elif linea.startswith('psql '):
                pasos.append(linea.split(':', 1)[0])
        return pasos

    def psql(self, desde=0):
        return [linea for linea in self.lineas()[desde:] if linea.startswith('psql ')]

    def registro_de_migrate(self):
        """La salida de `migrate` del último despliegue, en registros/ (fuera de releases/: queda aunque la versión se
        borre). Comprueba que la carpeta solo la lee root."""
        carpeta = self.base / 'registros'
        assert stat.S_IMODE(carpeta.stat().st_mode) == 0o700
        return sorted(carpeta.glob('migrate-*.log'))[-1]


@pytest.fixture
def entorno(tmp_path):
    return Entorno(tmp_path)


def bien(entorno, ref, *extra):
    hecho = entorno.desplegar(entorno.commits[ref], *extra)
    assert hecho.returncode == 0, hecho.salida
    assert 'se borra' not in hecho.salida
    return hecho


def test_migrate_que_falla_no_deja_su_version_y_revertir_vuelve_a_la_publicada(entorno):
    """B: el despliegue falla en migrate dos veces; su carpeta no se queda, la publicada sigue activa y atendiendo, el
    tercer intento sale bien y --revertir vuelve a la publicada (antes: a la carpeta fallida del mismo commit)."""
    bien(entorno, 'publicada')
    entorno.migrate_falla(True)
    for _ in range(2):
        hecho = entorno.desplegar(entorno.commits['nueva'])
        assert hecho.returncode == 1, hecho.salida
        assert 'contabilidad 0009' in hecho.salida
        assert entorno.releases() == ['publicada']
        assert entorno.activa == entorno.ejecutando == 'publicada'
        assert 'no quedó activa' in hecho.salida
    entorno.migrate_falla(False)
    bien(entorno, 'nueva')
    assert entorno.releases() == ['publicada', 'nueva'] and entorno.activa == entorno.ejecutando == 'nueva'

    hecho = entorno.desplegar('--revertir')
    assert hecho.returncode == 0, hecho.salida
    assert entorno.activa == entorno.ejecutando == 'publicada'
    assert entorno.releases() == ['publicada', 'nueva']


def test_la_version_anterior_sobrevive_a_la_limpieza_tras_varios_fallos(entorno):
    """C: cinco despliegues que fallan en migrate y uno bueno. La limpieza conserva 5 carpetas; con las fallidas dentro,
    la de la publicada se borraba y --revertir no tenía a dónde volver."""
    bien(entorno, 'anterior')
    bien(entorno, 'publicada')
    entorno.migrate_falla(True)
    for _ in range(5):
        hecho = entorno.desplegar(entorno.commits['nueva'])
        assert hecho.returncode == 1, hecho.salida
        assert entorno.activa == 'publicada'
    entorno.migrate_falla(False)
    bien(entorno, 'nueva')
    assert entorno.releases() == ['anterior', 'publicada', 'nueva']

    assert entorno.desplegar('--revertir').returncode == 0
    assert entorno.activa == entorno.ejecutando == 'publicada'


def test_salud_fallida_vuelve_a_la_anterior_y_borra_la_nueva(entorno):
    """F: la versión nueva se activa y no pasa la salud; el script vuelve a la publicada, sale con 1 y borra la carpeta
    de la nueva, así que --revertir va a la anterior de verdad y no a la que no arranca."""
    bien(entorno, 'anterior')
    bien(entorno, 'publicada')
    hecho = entorno.desplegar(entorno.commits['sin-salud'])
    assert hecho.returncode == 1, hecho.salida
    assert 'FALLO de salud' in hecho.salida
    assert entorno.releases() == ['anterior', 'publicada']
    assert entorno.activa == entorno.ejecutando == 'publicada'
    assert 'no quedó activa' in hecho.salida

    assert entorno.desplegar('--revertir').returncode == 0
    assert entorno.activa == entorno.ejecutando == 'anterior'


def test_primera_instalacion_con_salud_fallida_conserva_su_version(entorno):
    """Sin `current` no hay a qué volver: la versión se queda activa aunque no pase la salud, el script sale con 1 y su
    carpeta no se borra. Antes, `readlink -f` de un `current` que no existe daba su propia ruta, la vuelta «a la
    anterior» la activaba y `current` quedaba apuntando a sí mismo."""
    hecho = entorno.desplegar(entorno.commits['sin-salud'], '--primera-instalacion', 'admin@example.test')
    assert hecho.returncode == 1, hecho.salida
    assert 'FALLO de salud' in hecho.salida and 'se borra' not in hecho.salida
    assert os.readlink(entorno.base / 'current') != str(entorno.base / 'current'), 'current apunta a sí mismo'
    assert entorno.releases() == ['sin-salud'] and entorno.activa == 'sin-salud'
    assert len(list((entorno.raiz / 'credenciales').glob('admin-pruebas-*.txt'))) == 1


def test_primera_instalacion_que_falla_en_migrate_no_toca_nada(entorno):
    """Sin `current`, un fallo antes de activar tampoco borra: sale con 1 y la carpeta queda para revisarla."""
    entorno.migrate_falla(True)
    hecho = entorno.desplegar(entorno.commits['publicada'], '--primera-instalacion', 'admin@example.test')
    assert hecho.returncode == 1, hecho.salida
    assert 'se borra' not in hecho.salida
    assert entorno.releases() == ['publicada'] and not (entorno.base / 'current').exists()


def test_despliegue_bueno_con_la_base_detras_de_un_enlace_conserva_su_version(tmp_path):
    """La guarda compara rutas resueltas: si /opt/facturaporaqui (o una carpeta de encima) fuera un enlace,
    `readlink -f current` no coincidiría letra a letra con la ruta de la versión y se borraría la que acaba de
    activarse."""
    (tmp_path / 'instalacion-real').mkdir()
    (tmp_path / 'instalacion').symlink_to(tmp_path / 'instalacion-real')
    entorno = Entorno(tmp_path)
    bien(entorno, 'publicada')
    bien(entorno, 'nueva')
    assert entorno.releases() == ['publicada', 'nueva'] and entorno.activa == entorno.ejecutando == 'nueva'


def test_matar_el_script_durante_migrate_espera_a_migrate_y_despues_limpia(entorno):
    """Un kill (SIGTERM solo al bash del script) mientras migrate corre: el script espera a que migrate termine, sale con
    143 y solo entonces borra la carpeta; antes la borraba al momento con migrate todavía trabajando dentro."""
    bien(entorno, 'publicada')
    (entorno.sim / 'migrate-lento').touch()
    proceso = subprocess.Popen(['bash', str(entorno.script), 'pruebas', entorno.commits['nueva']], env=entorno.env,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    registro = entorno.sim / 'registro'
    limite = time.monotonic() + 60
    while 'migrate empieza' not in (registro.read_text() if registro.exists() else ''):
        assert time.monotonic() < limite and proceso.poll() is None, 'migrate no llegó a empezar'
        time.sleep(0.05)
    proceso.terminate()
    salida, _ = proceso.communicate(timeout=60)
    assert proceso.returncode == 143, salida
    texto = registro.read_text()
    assert 'migrate termina' in texto and 'su carpeta sigue' in texto, texto
    assert 'no quedó activa' in salida
    assert entorno.releases() == ['publicada'] and entorno.activa == entorno.ejecutando == 'publicada'


def test_una_version_que_no_quedo_activa_y_aun_se_usa_se_aparta_sin_borrarla(entorno):
    """Si al salir un proceso sigue trabajando dentro de la carpeta, no se borra: se aparta con un nombre oculto, que
    --revertir y la limpieza no ven, así que la vuelta sigue yendo a la publicada."""
    bien(entorno, 'publicada')
    entorno.migrate_falla(True)
    (entorno.sim / 'migrate-ocupa').touch()
    try:
        hecho = entorno.desplegar(entorno.commits['nueva'])
        assert hecho.returncode == 1, hecho.salida
        assert 'aún la usa un proceso' in hecho.salida and 'se borra' not in hecho.salida
        apartadas = [r for r in (entorno.base / 'releases').iterdir() if r.name.startswith('.no-activa-')]
        assert len(apartadas) == 1 and entorno.version(apartadas[0]) == 'nueva'
        assert entorno.releases() == ['publicada'] and entorno.activa == 'publicada'
    finally:
        ocupante = entorno.sim / 'ocupante'
        if ocupante.exists():
            try:
                os.kill(int(ocupante.read_text()), 15)
            except ProcessLookupError:
                pass
    (entorno.sim / 'migrate-ocupa').unlink()
    entorno.migrate_falla(False)
    bien(entorno, 'nueva')
    assert entorno.desplegar('--revertir').returncode == 0
    assert entorno.activa == entorno.ejecutando == 'publicada'


CON_LOCK_TIMEOUT = '-c app.platform=on -c lock_timeout=5s'


@pytest.mark.parametrize('error', ['LockNotAvailable', 'DeadlockDetected'])
def test_migrate_que_no_consigue_un_bloqueo_se_repite_y_publica(entorno, error):
    """C2E-3: migrate va con lock_timeout=5s y, si el primer intento acaba por lock_timeout (55P03) o por un
    interbloqueo (40P01), se repite tras una pausa y el despliegue sigue y publica. Antes migrate iba sin lock_timeout
    ni reintento: un fallo así paraba el despliegue. La salida de cada intento queda en registros/, sin la URL de la
    base."""
    bien(entorno, 'publicada')
    antes = len(entorno.migrates())
    (entorno.sim / 'migrate-bloqueo-luego-bien').write_text(error)
    hecho = entorno.desplegar(entorno.commits['nueva'])
    assert hecho.returncode == 0, hecho.salida
    assert entorno.migrates()[antes:] == [CON_LOCK_TIMEOUT] * 2
    assert entorno.pausas() == ['10']
    assert 'se repite migrate en 10 s (intento 2 de 3)' in hecho.salida
    assert 'migrate: bien en el intento 2 de 3' in hecho.salida and 'se borra' not in hecho.salida
    assert f'psycopg.errors.{error}' in hecho.salida   # la salida de migrate también se ve
    assert entorno.releases() == ['publicada', 'nueva'] and entorno.activa == entorno.ejecutando == 'nueva'
    registro = entorno.registro_de_migrate()
    assert str(registro) in hecho.salida
    texto = registro.read_text()
    assert texto.count('== intento ') == 2 and '== intento 2 de 3, lock_timeout=5s' in texto
    migracion = {'LockNotAvailable': '0010_clases_de_cuenta', 'DeadlockDetected': '0011_libro_diario'}[error]
    assert f'  Applying contabilidad.{migracion}...Traceback (most recent call last):\n' in texto
    assert 'postgresql://' not in texto


def test_migrate_que_nunca_consigue_el_bloqueo_agota_los_intentos_y_no_publica(entorno):
    """C2E-3: si los tres intentos acaban por lock_timeout, el despliegue se detiene con un mensaje que dice cuántos
    intentos hubo y qué hacer; la versión nueva se borra al salir y la publicada sigue activa y atendiendo, así que
    --revertir después de un despliegue bueno vuelve a ella."""
    bien(entorno, 'publicada')
    antes = len(entorno.migrates())
    (entorno.sim / 'migrate-bloqueo-siempre').write_text('LockNotAvailable')
    hecho = entorno.desplegar(entorno.commits['nueva'])
    assert hecho.returncode == 1, hecho.salida
    assert entorno.migrates()[antes:] == [CON_LOCK_TIMEOUT] * 3
    assert entorno.pausas() == ['10', '10']
    assert 'FALLO de migrate: en los 3 intentos' in hecho.salida and 'pg_stat_activity' in hecho.salida
    assert 'repite el despliegue' in hecho.salida
    assert 'no quedó activa' in hecho.salida
    assert entorno.releases() == ['publicada'] and entorno.activa == entorno.ejecutando == 'publicada'
    registro = entorno.registro_de_migrate()
    assert str(registro) in hecho.salida and registro.read_text().count('== intento ') == 3

    (entorno.sim / 'migrate-bloqueo-siempre').unlink()
    bien(entorno, 'nueva')
    assert entorno.desplegar('--revertir').returncode == 0
    assert entorno.activa == entorno.ejecutando == 'publicada'


@pytest.mark.parametrize('error', ['statement_timeout', '0009'])
def test_migrate_con_otro_error_no_se_repite(entorno, error):
    """C2E-3: cualquier otro fallo para el despliegue al primer intento, como antes. statement_timeout también es un
    OperationalError que empieza por «canceling statement»; 0009 cuando agota sus propios intentos acaba en
    RuntimeError, aunque su causa sea un lock_timeout: ya repitió ocho veces y su mensaje dice qué hacer."""
    bien(entorno, 'publicada')
    antes = len(entorno.migrates())
    (entorno.sim / 'migrate-otro-error').write_text(error)
    hecho = entorno.desplegar(entorno.commits['nueva'])
    assert hecho.returncode == 1, hecho.salida
    assert entorno.migrates()[antes:] == [CON_LOCK_TIMEOUT]
    assert entorno.pausas() == [] and 'se repite migrate' not in hecho.salida
    assert 'FALLO de migrate en el intento 1 de 3; no se repite' in hecho.salida
    assert 'no quedó activa' in hecho.salida
    assert entorno.releases() == ['publicada'] and entorno.activa == entorno.ejecutando == 'publicada'
    registro = entorno.registro_de_migrate()
    final = {'statement_timeout': 'django.db.utils.OperationalError: canceling statement due to statement timeout',
             '0009': 'RuntimeError: contabilidad 0009: en 8 intentos'}[error]
    assert final in hecho.salida and final in registro.read_text()
    assert registro.read_text().count('== intento ') == 1


# ---------------------------------------------------------------------------------------------------------------------
# Roles de la base (C2E-4): con <entorno>.migraciones.env, migrate y createcachetable van con el rol dueño y el resto con
# el de la aplicación; después se aplican y se comprueban los privilegios. Sin el archivo, un solo rol.

ORDENES = {'migrate', 'createcachetable', 'collectstatic', 'check', 'claves_firma', 'pg_dump'}


def test_sin_archivo_de_migraciones_todo_va_con_un_solo_rol(entorno):
    """Como siempre: todas las órdenes con el rol del .env, ningún psql, nada como postgres, y lo dice."""
    hecho = bien(entorno, 'publicada')
    assert entorno.roles() == {orden: {'simulada'} for orden in ORDENES}
    assert entorno.psql() == [] and not any(linea.startswith('postgres ::') for linea in entorno.lineas('runuser'))
    assert '  un solo rol de base de datos: sin paso de privilegios' in hecho.salida
    assert entorno.pasos() == ['migrate', 'createcachetable', 'collectstatic', 'check', 'claves_firma']


@pytest.mark.parametrize('comilla', ['', "'", '"'])
def test_con_dos_roles_solo_migrate_y_la_cache_van_con_el_dueno(entorno, comilla):
    """El dueño solo hace migrate y createcachetable; el volcado previo, los estáticos, check y claves_firma van con el
    rol de la aplicación. Después de la caché y antes de los estáticos, como postgres, privilegios.sql y su comprobación
    con los dos roles y la base. La URL del dueño no pasa por ninguna línea de órdenes, no sale por pantalla ni queda en el
    registro de migrate, y a Python solo le llega como DATABASE_URL. --revertir no toca la base."""
    bien(entorno, 'publicada')
    entorno.dos_roles(comilla=comilla)
    desde = entorno.marca()
    hecho = bien(entorno, 'nueva')
    assert entorno.roles(desde) == {'pg_dump': {ROL_APP}, 'migrate': {ROL_DUENO}, 'createcachetable': {ROL_DUENO},
                                    'collectstatic': {ROL_APP}, 'check': {ROL_APP}, 'claves_firma': {ROL_APP}}
    assert entorno.pasos(desde) == ['migrate', 'createcachetable', 'psql privilegios', 'psql comprobar', 'collectstatic',
                                    'check', 'claves_firma']
    assert entorno.migrates()[-1] == CON_LOCK_TIMEOUT
    for linea in entorno.psql(desde):
        assert f'-v dueno={ROL_DUENO} -v app={ROL_APP} -d base_sim' in linea and '-p 5432' in linea, linea
        assert 'ON_ERROR_STOP=1' in linea
    como_postgres = [linea for linea in entorno.lineas('runuser') if linea.startswith('postgres ::')]
    assert len(como_postgres) == 2 and all(' psql ' in linea for linea in como_postgres)
    assert f'privilegios: migrate con {ROL_DUENO} (dueño); la aplicación, como {ROL_APP}: aplicados y comprobados, 0 faltas' in hecho.salida
    for texto in (hecho.salida, '\n'.join(entorno.lineas('runuser')), entorno.registro_de_migrate().read_text()):
        assert CLAVE_DUENO not in texto and 'postgresql://' not in texto
    assert not any('con otro nombre' in linea for linea in entorno.lineas())
    assert entorno.releases() == ['publicada', 'nueva'] and entorno.activa == entorno.ejecutando == 'nueva'

    desde = entorno.marca()
    assert entorno.desplegar('--revertir').returncode == 0
    # La base no se toca: solo los estáticos de la versión de destino, con el rol de la aplicación (sin 0018 en ninguna).
    assert entorno.activa == entorno.ejecutando == 'publicada' and entorno.pasos(desde) == ['collectstatic']
    assert entorno.roles(desde) == {'collectstatic': {ROL_APP}}


def test_migrate_con_el_dueno_conserva_los_intentos(entorno):
    """Con dos roles, migrate sigue con lock_timeout=5s y se repite igual ante un lock_timeout: los dos intentos, con
    el dueño."""
    bien(entorno, 'publicada')
    entorno.dos_roles()
    desde, antes = entorno.marca(), len(entorno.migrates())
    (entorno.sim / 'migrate-bloqueo-luego-bien').write_text('LockNotAvailable')
    hecho = entorno.desplegar(entorno.commits['nueva'])
    assert hecho.returncode == 0, hecho.salida
    assert entorno.migrates()[antes:] == [CON_LOCK_TIMEOUT] * 2 and entorno.pausas() == ['10']
    assert entorno.pasos(desde)[:3] == ['migrate', 'migrate', 'createcachetable'] and entorno.roles(desde)['migrate'] == {ROL_DUENO}
    assert 'migrate: bien en el intento 2 de 3' in hecho.salida and entorno.activa == 'nueva'


def test_privilegios_con_faltas_no_publica(entorno):
    """Si la comprobación devuelve alguna falta, el despliegue las muestra, sale con 1 antes de los estáticos y de activar,
    y la versión nueva se borra; corregido, publica."""
    bien(entorno, 'publicada')
    entorno.dos_roles()
    faltas = ['tabla pos_sale: el rol de la aplicación tiene TRUNCATE', 'base base_sim: PUBLIC tiene TEMPORARY']
    (entorno.sim / 'privilegios-faltas').write_text('\n'.join(faltas) + '\n')
    desde = entorno.marca()
    hecho = entorno.desplegar(entorno.commits['nueva'])
    assert hecho.returncode == 1, hecho.salida
    assert f'FALLO de privilegios: 2 falta(s) en la separación entre {ROL_DUENO} (dueño) y {ROL_APP}' in hecho.salida
    assert all(f'    {falta}' in hecho.salida for falta in faltas) and 'la versión nueva no se activa' in hecho.salida
    assert entorno.pasos(desde) == ['migrate', 'createcachetable', 'psql privilegios', 'psql comprobar']
    assert 'no quedó activa' in hecho.salida
    assert entorno.releases() == ['publicada'] and entorno.activa == entorno.ejecutando == 'publicada'

    (entorno.sim / 'privilegios-faltas').unlink()
    bien(entorno, 'nueva')
    assert entorno.releases() == ['publicada', 'nueva'] and entorno.activa == entorno.ejecutando == 'nueva'


def test_privilegios_que_no_se_pueden_aplicar_no_publica(entorno):
    """Si privilegios.sql falla (p. ej. su lock_timeout), no se comprueba ni se activa nada."""
    bien(entorno, 'publicada')
    entorno.dos_roles()
    (entorno.sim / 'privilegios-falla').touch()
    desde = entorno.marca()
    hecho = entorno.desplegar(entorno.commits['nueva'])
    assert hecho.returncode == 1, hecho.salida
    assert 'FALLO de privilegios: no se pudo aplicar privilegios.sql; la versión nueva no se activa' in hecho.salida
    assert entorno.pasos(desde) == ['migrate', 'createcachetable', 'psql privilegios']
    assert entorno.releases() == ['publicada'] and entorno.activa == entorno.ejecutando == 'publicada'


@pytest.mark.parametrize('contenido, mensaje', [
    ('', 'no trae FPA_DATABASE_URL_MIGRACIONES'),
    ('FPA_DATABASE_URL_MIGRACIONES=\n', 'no trae FPA_DATABASE_URL_MIGRACIONES'),
    (f'FPA_DATABASE_URL_MIGRACIONES=postgresql://{ROL_DUENO}:{CLAVE_DUENO}@127.0.0.1:5432/otra_base\n', 'la misma base'),
    (f'FPA_DATABASE_URL_MIGRACIONES=postgresql://:{CLAVE_DUENO}@127.0.0.1:5432/base_sim\n', 'no nombran un rol cada uno'),
])
def test_archivo_de_migraciones_que_no_sirve_no_empieza(entorno, contenido, mensaje):
    """Si el archivo existe y no trae la URL, o es de otra base, o no nombra un rol, el despliegue no empieza: ni
    volcado, ni migrate, ni carpeta de versión; no muestra la URL. --revertir, que no toca la base, sigue funcionando."""
    bien(entorno, 'anterior')
    bien(entorno, 'publicada')
    entorno.dos_roles()
    entorno.migraciones.write_text(contenido)
    desde = entorno.marca()
    hecho = entorno.desplegar(entorno.commits['nueva'])
    assert hecho.returncode == 1, hecho.salida
    assert 'FALLO: ' in hecho.salida and mensaje in hecho.salida and 'No se despliega.' in hecho.salida
    assert CLAVE_DUENO not in hecho.salida and 'postgresql://' not in hecho.salida
    assert entorno.lineas()[desde:] == [] and entorno.releases() == ['anterior', 'publicada']
    assert entorno.activa == entorno.ejecutando == 'publicada'

    assert entorno.desplegar('--revertir').returncode == 0
    assert entorno.activa == entorno.ejecutando == 'anterior'


def test_preparado_sin_cambiar_es_un_solo_rol(entorno):
    """Entre `roles-bd.sh --preparar` y `--cambiar` las dos URL nombran al mismo rol (el dueño): todo va con él, sin
    paso de privilegios, y lo dice."""
    bien(entorno, 'publicada')
    entorno.dos_roles(app=ROL_DUENO)
    desde = entorno.marca()
    hecho = bien(entorno, 'nueva')
    assert entorno.roles(desde) == {orden: {ROL_DUENO} for orden in ORDENES}
    assert entorno.psql(desde) == [] and not any(linea.startswith('postgres ::') for linea in entorno.lineas('runuser'))
    assert '  un solo rol de base de datos (preparado, sin cambiar): sin paso de privilegios' in hecho.salida


def test_primera_instalacion_con_dos_roles(entorno):
    """La instalación base (start_installation) solo escribe datos: va con el rol de la aplicación, después de que el
    dueño migre y de comprobar los privilegios."""
    entorno.dos_roles()
    hecho = entorno.desplegar(entorno.commits['publicada'], '--primera-instalacion', 'admin@example.test')
    assert hecho.returncode == 0, hecho.salida
    assert entorno.pasos() == ['migrate', 'createcachetable', 'psql privilegios', 'psql comprobar', 'collectstatic', 'check',
                               'claves_firma', 'start_installation']
    assert entorno.roles()['start_installation'] == {ROL_APP} and entorno.roles()['migrate'] == {ROL_DUENO}
    assert entorno.activa == entorno.ejecutando == 'publicada'


# ---------------------------------------------------------------------------------------------------------------------
# Vueltas (17/11/2026): la versión de destino recoge sus estáticos antes del reinicio y, si el código que se deja trae
# contabilidad 0018 y el de destino no, 0018 se deshace con el código que la trae (REV-P0-2). El entorno de cada versión,
# con copias (UV_LINK_MODE=copy), y una versión a medias no se queda.

def test_salud_fallida_la_anterior_recoge_sus_estaticos_antes_del_reinicio(entorno):
    """Sin volver a recogerlos, la anterior quedaba atendiendo con los estáticos de la que no pasó la salud."""
    bien(entorno, 'publicada')
    desde = len(entorno.lineas('orden'))
    hecho = entorno.desplegar(entorno.commits['sin-salud'])
    assert hecho.returncode == 1 and 'FALLO de salud' in hecho.salida, hecho.salida
    assert entorno.orden(desde)[-3:] == ['restart sin-salud', f'publicada {COLLECTSTATIC}', 'restart publicada']
    assert entorno.estaticos == entorno.activa == entorno.ejecutando == 'publicada'
    assert VUELTA_0018 not in ' '.join(entorno.orden(desde))   # ninguna de las dos trae 0018


def test_revertir_recoge_los_estaticos_de_la_version_de_destino(entorno):
    bien(entorno, 'publicada')
    bien(entorno, 'nueva')
    assert entorno.estaticos == 'nueva'
    desde = len(entorno.lineas('orden'))
    hecho = entorno.desplegar('--revertir')
    assert hecho.returncode == 0, hecho.salida
    assert entorno.orden(desde) == [f'publicada {COLLECTSTATIC}', 'restart publicada']
    assert entorno.estaticos == entorno.activa == entorno.ejecutando == 'publicada'


def test_revertir_con_collectstatic_fallido_avisa_y_reinicia_igual(entorno):
    """Si la versión de destino no consigue recoger sus estáticos, la vuelta no se queda a medias (current ya cambió):
    avisa y reinicia en ella."""
    bien(entorno, 'publicada')
    bien(entorno, 'nueva')
    (entorno.sim / 'collectstatic-falla').write_text(entorno.commits['publicada'])
    hecho = entorno.desplegar('--revertir')
    assert hecho.returncode == 0, hecho.salida
    assert 'AVISO: collectstatic de ' in hecho.salida and 'repítelo a mano' in hecho.salida
    assert entorno.activa == entorno.ejecutando == 'publicada'


@pytest.mark.parametrize('dos_roles', [False, True], ids=['un-rol', 'dos-roles'])
def test_salud_fallida_deshace_0018_si_la_aplico_este_despliegue(entorno, dos_roles):
    """REV-P0-2: con 0018 aplicada, la versión anterior (sin el archivo, como f2f4e92) mostraría los seis módulos del
    recorrido a todas las empresas. Antes de activarla, 0018 se deshace con el código nuevo (con el rol dueño y el
    lock_timeout de migrate) y después la anterior recoge sus estáticos y se reinicia."""
    bien(entorno, 'publicada')
    if dos_roles:
        entorno.dos_roles()
    desde, orden = entorno.marca(), len(entorno.lineas('orden'))
    hecho = entorno.desplegar(entorno.commits['recorrido-sin-salud'])
    assert hecho.returncode == 1 and 'FALLO de salud' in hecho.salida, hecho.salida
    assert not entorno.aplicada_0018
    assert 'contabilidad 0018_modulos_del_recorrido deshecha' in hecho.salida
    assert entorno.vueltas() == [CON_LOCK_TIMEOUT]
    assert entorno.orden(orden)[0] == 'recorrido-sin-salud showmigrations contabilidad'   # antes de migrar
    # con la salud en rojo se lee otra vez si 0018 está aplicada (REV-INTEG-3) y se deshace antes de volver
    assert entorno.orden(orden)[-5:] == ['restart recorrido-sin-salud', 'recorrido-sin-salud showmigrations contabilidad',
                                         f'recorrido-sin-salud {VUELTA_0018}', f'publicada {COLLECTSTATIC}',
                                         'restart publicada']
    assert entorno.roles(desde)['migrate'] == {ROL_DUENO if dos_roles else 'simulada'}
    assert entorno.estaticos == entorno.activa == entorno.ejecutando == 'publicada'
    assert entorno.releases() == ['publicada'] and 'no quedó activa' in hecho.salida


def test_salud_fallida_deshace_0018_aunque_ya_estuviera_aplicada(entorno):
    """REV-INTEG-3: 0018 sigue a la versión que queda atendiendo. Si ya estaba aplicada (p. ej. una vuelta anterior que no
    pudo deshacerla y lo avisó), la anterior la mostraría igual a todas las empresas: la vuelta por la salud también la
    deshace. Antes solo deshacía la que había aplicado ese mismo despliegue y dejaba ese estado como estaba."""
    bien(entorno, 'publicada')
    (entorno.sim / 'aplicada-0018').touch()
    desde = len(entorno.lineas('orden'))
    hecho = entorno.desplegar(entorno.commits['recorrido-sin-salud'])
    assert hecho.returncode == 1, hecho.salida
    assert not entorno.aplicada_0018 and entorno.vueltas() == [CON_LOCK_TIMEOUT]
    assert 'contabilidad 0018_modulos_del_recorrido deshecha' in hecho.salida
    assert entorno.orden(desde)[-5:] == ['restart recorrido-sin-salud', 'recorrido-sin-salud showmigrations contabilidad',
                                         f'recorrido-sin-salud {VUELTA_0018}', f'publicada {COLLECTSTATIC}',
                                         'restart publicada']
    assert entorno.estaticos == entorno.activa == entorno.ejecutando == 'publicada'


def test_salud_fallida_con_0018_que_no_se_deshace_avisa_una_vez(entorno):
    """Si la vuelta de 0018 no sale en la rama de la salud, se avisa y la vuelta a la anterior sigue; al salir, el trap no
    lo intenta otra vez ni vuelve a recoger los estáticos (ya lo hizo la rama de la salud)."""
    bien(entorno, 'publicada')
    (entorno.sim / 'vuelta-0018-falla').touch()
    desde = len(entorno.lineas('orden'))
    hecho = entorno.desplegar(entorno.commits['recorrido-sin-salud'])
    assert hecho.returncode == 1, hecho.salida
    assert hecho.salida.count('AVISO: contabilidad 0018_modulos_del_recorrido sigue aplicada') == 1
    assert entorno.aplicada_0018 and entorno.vueltas() == [CON_LOCK_TIMEOUT]
    assert entorno.orden(desde)[-2:] == [f'publicada {COLLECTSTATIC}', 'restart publicada']
    assert entorno.orden(desde).count(f'publicada {COLLECTSTATIC}') == 1
    assert entorno.estaticos == entorno.activa == entorno.ejecutando == 'publicada'


def test_salud_fallida_entre_versiones_con_0018_no_la_toca(entorno):
    bien(entorno, 'recorrido')
    assert entorno.aplicada_0018
    hecho = entorno.desplegar(entorno.commits['recorrido-sin-salud'])
    assert hecho.returncode == 1, hecho.salida
    assert entorno.aplicada_0018 and entorno.vueltas() == []
    assert entorno.estaticos == entorno.activa == entorno.ejecutando == 'recorrido'


@pytest.mark.parametrize('dos_roles', [False, True], ids=['un-rol', 'dos-roles'])
def test_revertir_deshace_0018_con_el_codigo_que_la_trae(entorno, dos_roles):
    """--revertir de una versión con 0018 a una sin ella: primero se mira si 0018 está aplicada y se deshace con el
    código que se deja; después la de destino recoge sus estáticos y se reinicia."""
    bien(entorno, 'publicada')
    if dos_roles:
        entorno.dos_roles()
    bien(entorno, 'recorrido')
    assert entorno.aplicada_0018 and entorno.estaticos == 'recorrido'
    desde, orden = entorno.marca(), len(entorno.lineas('orden'))
    hecho = entorno.desplegar('--revertir')
    assert hecho.returncode == 0, hecho.salida
    assert not entorno.aplicada_0018 and entorno.vueltas() == [CON_LOCK_TIMEOUT]
    assert entorno.orden(orden) == ['recorrido showmigrations contabilidad', f'recorrido {VUELTA_0018}',
                                    f'publicada {COLLECTSTATIC}', 'restart publicada']
    dueno = ROL_DUENO if dos_roles else 'simulada'
    assert entorno.roles(desde) == {'showmigrations': {dueno}, 'migrate': {dueno},
                                    'collectstatic': {ROL_APP if dos_roles else 'simulada'}}
    assert entorno.estaticos == entorno.activa == entorno.ejecutando == 'publicada'


def test_revertir_entre_dos_versiones_con_0018_no_toca_la_base(entorno):
    bien(entorno, 'recorrido')
    bien(entorno, 'recorrido-2')
    desde = len(entorno.lineas('orden'))
    hecho = entorno.desplegar('--revertir')
    assert hecho.returncode == 0, hecho.salida
    assert entorno.aplicada_0018 and entorno.vueltas() == []
    assert entorno.orden(desde) == [f'recorrido {COLLECTSTATIC}', 'restart recorrido']


@pytest.mark.parametrize('falla', ['vuelta', 'roles'])
def test_revertir_con_0018_que_no_se_puede_deshacer_avisa_y_vuelve(entorno, falla):
    """Si la vuelta de 0018 no sale (un bloqueo) o el archivo de roles no sirve, --revertir lo avisa con la orden que
    falta y vuelve igual a la versión anterior: el código vuelve antes que el menú."""
    bien(entorno, 'publicada')
    bien(entorno, 'recorrido')
    if falla == 'vuelta':
        (entorno.sim / 'vuelta-0018-falla').touch()
    else:
        entorno.dos_roles()
        entorno.migraciones.write_text('')
    hecho = entorno.desplegar('--revertir')
    assert hecho.returncode == 0, hecho.salida
    aviso = {'vuelta': 'AVISO: contabilidad 0018_modulos_del_recorrido sigue aplicada: deshazla a mano',
             'roles': 'no sirve: contabilidad 0018_modulos_del_recorrido no se deshace'}[falla]
    assert aviso in hecho.salida and 'migrate contabilidad 0017_funciones_libro_search_path' in hecho.salida
    assert entorno.aplicada_0018
    assert entorno.estaticos == entorno.activa == entorno.ejecutando == 'publicada'
    assert CLAVE_DUENO not in hecho.salida and 'postgresql://' not in hecho.salida


def test_sin_poder_leer_las_migraciones_no_se_migra(entorno):
    """Si no se puede saber si 0018 ya estaba aplicada, el despliegue no empieza a migrar (la vuelta por la salud no
    sabría qué deshacer) y la versión nueva se borra."""
    bien(entorno, 'publicada')
    (entorno.sim / 'showmigrations-falla').touch()
    antes = len(entorno.migrates())
    hecho = entorno.desplegar(entorno.commits['recorrido'])
    assert hecho.returncode == 1, hecho.salida
    assert 'no se pudo leer qué migraciones de contabilidad están aplicadas; no se migra' in hecho.salida
    assert entorno.migrates()[antes:] == [] and not entorno.aplicada_0018
    assert entorno.releases() == ['publicada'] and entorno.activa == entorno.ejecutando == 'publicada'
    assert 'no se pudo leer si' not in hecho.salida and entorno.vueltas() == []   # al salir no se lee otra vez


# ---------------------------------------------------------------------------------------------------------------------
# REV-INTEG-1 a 3 (18/11/2026): 0018 sigue al código que queda atendiendo, también cuando el despliegue sale sin
# activarse, y los estáticos, a la versión que atiende.

# (marca, dos roles, 0018 ya aplicada antes, la nueva ya recogió sus estáticos)
SALIDAS_SIN_ACTIVARSE = {
    'privilegios': ('privilegios-faltas', True, False, False),
    'createcachetable': ('falla-createcachetable', False, False, False),
    'collectstatic': ('collectstatic-falla', False, False, True),
    'check': ('falla-check', False, False, True),
    'check-dos-roles': ('falla-check', True, False, True),
    'claves_firma': ('falla-claves_firma', False, False, True),
    'migrate-tras-0018': ('falla-tras-0018', False, False, False),
    'migrate-tras-0018-dos-roles': ('falla-tras-0018', True, False, False),
    'check-con-0018-ya-aplicada': ('falla-check', False, True, True),
}


@pytest.mark.parametrize('caso', list(SALIDAS_SIN_ACTIVARSE))
def test_salida_sin_activarse_deshace_0018_y_devuelve_los_estaticos(entorno, caso):
    """REV-INTEG-1: un despliegue de una versión con 0018 que migra y sale sin activarse (falla createcachetable, faltan
    privilegios, falla collectstatic, check --deploy o claves_firma, o migrate falla después de 0018) dejaba 0018
    aplicada con la publicada atendiendo, que muestra los seis módulos del recorrido a todas las empresas, y con los
    estáticos de la versión que no quedó (collectstatic --clear ya había borrado los de la publicada). Al salir, 0018 se
    deshace con el código nuevo (con el rol dueño y el lock_timeout de migrate) y la publicada recoge otra vez sus
    estáticos si la nueva ya los había recogido; no se reinicia nada (el código que atiende no cambió). Con un solo rol,
    además, `django_dueno` dentro del trap de salida devolvía el estado con que salía el guion (un `return` sin número):
    `aplicada_0018` daba «no se pudo leer»."""
    marca, dos_roles, ya_aplicada, recogio = SALIDAS_SIN_ACTIVARSE[caso]
    bien(entorno, 'publicada')
    if dos_roles:
        entorno.dos_roles()
    if ya_aplicada:
        (entorno.sim / 'aplicada-0018').touch()
    contenido = {'collectstatic-falla': entorno.commits['recorrido'],   # solo falla el collectstatic de la nueva
                 'privilegios-faltas': 'tabla pos_sale: el rol de la aplicación tiene TRUNCATE\n'}.get(marca, '')
    (entorno.sim / marca).write_text(contenido)
    desde, orden = entorno.marca(), len(entorno.lineas('orden'))
    hecho = entorno.desplegar(entorno.commits['recorrido'])
    assert hecho.returncode != 0, hecho.salida
    assert 'no quedó activa' in hecho.salida and entorno.releases() == ['publicada']
    assert entorno.activa == entorno.ejecutando == 'publicada'
    assert not entorno.aplicada_0018, hecho.salida
    assert entorno.vueltas() == [CON_LOCK_TIMEOUT] and 'contabilidad 0018_modulos_del_recorrido deshecha' in hecho.salida
    assert 'no se pudo leer si' not in hecho.salida and 'sigue aplicada' not in hecho.salida
    assert entorno.estaticos == 'publicada'
    pasos = entorno.orden(orden)
    assert not any(paso.startswith('restart ') for paso in pasos)
    final = [f'recorrido {VUELTA_0018}'] + ([f'publicada {COLLECTSTATIC}'] if recogio else [])
    assert pasos[-len(final):] == final, pasos
    assert (f'publicada {COLLECTSTATIC}' in pasos) == recogio
    assert entorno.roles(desde)['migrate'] == {ROL_DUENO if dos_roles else 'simulada'}


def test_salida_sin_activarse_de_una_version_sin_0018_devuelve_los_estaticos(entorno):
    """REV-INTEG-1, estáticos: también sin 0018, si la nueva ya recogió sus estáticos y check --deploy falla, la publicada
    los recoge otra vez al salir; la base no se toca."""
    bien(entorno, 'publicada')
    (entorno.sim / 'falla-check').touch()
    orden = len(entorno.lineas('orden'))
    hecho = entorno.desplegar(entorno.commits['nueva'])
    assert hecho.returncode == 1, hecho.salida
    assert entorno.orden(orden)[-2:] == ['nueva check --deploy --fail-level ERROR', f'publicada {COLLECTSTATIC}']
    assert entorno.vueltas() == [] and 'showmigrations' not in ' '.join(entorno.orden(orden))
    assert entorno.estaticos == entorno.activa == entorno.ejecutando == 'publicada'
    assert entorno.releases() == ['publicada']


def test_salida_sin_activarse_entre_versiones_con_0018_no_la_toca(entorno):
    """Si la versión que sigue atendiendo también trae 0018, al salir no se deshace (solo vuelven sus estáticos)."""
    bien(entorno, 'recorrido')
    (entorno.sim / 'falla-check').touch()
    hecho = entorno.desplegar(entorno.commits['recorrido-2'])
    assert hecho.returncode == 1, hecho.salida
    assert entorno.aplicada_0018 and entorno.vueltas() == []
    assert entorno.estaticos == entorno.activa == entorno.ejecutando == 'recorrido'


def test_matar_el_script_tras_aplicar_0018_la_deshace(entorno):
    """REV-INTEG-1, señal: un SIGTERM mientras migrate aplica 0018. El script espera a migrate, sale con 143 y, al salir,
    deshace 0018 antes de borrar la carpeta (con un solo rol: el `return` sin número de django_dueno)."""
    bien(entorno, 'publicada')
    (entorno.sim / 'migrate-lento').touch()
    proceso = subprocess.Popen(['bash', str(entorno.script), 'pruebas', entorno.commits['recorrido']], env=entorno.env,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    registro = entorno.sim / 'registro'
    limite = time.monotonic() + 60
    while 'migrate empieza' not in (registro.read_text() if registro.exists() else ''):
        assert time.monotonic() < limite and proceso.poll() is None, 'migrate no llegó a empezar'
        time.sleep(0.05)
    proceso.terminate()
    salida, _ = proceso.communicate(timeout=60)
    assert proceso.returncode == 143, salida
    assert not entorno.aplicada_0018 and entorno.vueltas() == [CON_LOCK_TIMEOUT], salida
    assert 'contabilidad 0018_modulos_del_recorrido deshecha' in salida and 'no quedó activa' in salida
    assert entorno.releases() == ['publicada'] and entorno.activa == entorno.ejecutando == 'publicada'


@pytest.mark.parametrize('dos_roles', [False, True], ids=['un-rol', 'dos-roles'])
def test_revertir_a_una_version_con_0018_la_vuelve_a_aplicar(entorno, dos_roles):
    """REV-INTEG-2: publicada → recorrido → --revertir (a la publicada: deshace 0018) → --revertir (de vuelta al
    recorrido). Antes, el recorrido quedaba atendiendo sin 0018: sin los seis módulos del menú y sin los permisos de
    escritura del asiento, y nada lo avisaba. Ahora, ya atendiendo el código que oculta los módulos, 0018 se aplica otra
    vez con ese código (rol dueño y lock_timeout de migrate)."""
    bien(entorno, 'publicada')
    if dos_roles:
        entorno.dos_roles()
    bien(entorno, 'recorrido')
    assert entorno.desplegar('--revertir').returncode == 0
    assert entorno.activa == 'publicada' and not entorno.aplicada_0018
    desde, orden = entorno.marca(), len(entorno.lineas('orden'))
    hecho = entorno.desplegar('--revertir')
    assert hecho.returncode == 0, hecho.salida
    assert entorno.activa == entorno.ejecutando == entorno.estaticos == 'recorrido'
    assert entorno.aplicada_0018 and entorno.aplicaciones_0018() == [CON_LOCK_TIMEOUT]
    assert entorno.orden(orden) == [f'recorrido {COLLECTSTATIC}', 'restart recorrido', 'recorrido showmigrations contabilidad',
                                    'recorrido migrate contabilidad 0018_modulos_del_recorrido --noinput']
    assert 'contabilidad 0018_modulos_del_recorrido aplicada' in hecho.salida
    dueno = ROL_DUENO if dos_roles else 'simulada'
    assert entorno.roles(desde) == {'showmigrations': {dueno}, 'migrate': {dueno},
                                    'collectstatic': {ROL_APP if dos_roles else 'simulada'}}
    assert CLAVE_DUENO not in hecho.salida and 'postgresql://' not in hecho.salida


@pytest.mark.parametrize('falla', ['migrate', 'roles', 'sin-0017', 'lectura', 'salud'])
def test_revertir_a_una_version_con_0018_que_no_se_puede_aplicar(entorno, falla):
    """--revertir hacia el recorrido sin poder aplicar 0018: si migrate contabilidad 0018 no sale, si el archivo de roles
    no sirve o si no se puede leer el estado, se avisa con la orden que falta y la vuelta queda hecha (sale con el estado
    de la salud). Si a la base le falta también 0017, --revertir no migra (no es solo el menú) y lo avisa. Con la salud
    fallida en el recorrido, 0018 se aplica igual (es el código que atiende) y sale con 1."""
    bien(entorno, 'publicada')
    bien(entorno, 'recorrido')
    assert entorno.desplegar('--revertir').returncode == 0 and not entorno.aplicada_0018
    if falla == 'migrate':
        (entorno.sim / 'vuelta-0018-falla').touch()
    elif falla == 'roles':
        entorno.dos_roles()
        entorno.migraciones.write_text('')
    elif falla == 'sin-0017':
        (entorno.sim / 'sin-0017').touch()
    elif falla == 'lectura':
        (entorno.sim / 'showmigrations-falla').touch()
    else:
        (entorno.base / 'releases' / next(r.name for r in (entorno.base / 'releases').iterdir()
                                          if entorno.version(r) == 'recorrido') / 'salud-falla').touch()
    hecho = entorno.desplegar('--revertir')
    assert hecho.returncode == (1 if falla == 'salud' else 0), hecho.salida
    assert entorno.activa == entorno.ejecutando == entorno.estaticos == 'recorrido'
    aviso = {'migrate': 'AVISO: contabilidad 0018_modulos_del_recorrido no se volvió a aplicar',
             'roles': 'no sirve: contabilidad 0018_modulos_del_recorrido no se vuelve a aplicar',
             'sin-0017': 'AVISO: a la base le faltan más migraciones de contabilidad que 0018_modulos_del_recorrido',
             'lectura': 'AVISO: no se pudo leer si contabilidad 0018_modulos_del_recorrido está aplicada',
             'salud': 'contabilidad 0018_modulos_del_recorrido aplicada'}[falla]
    assert aviso in hecho.salida, hecho.salida
    assert entorno.aplicada_0018 == (falla == 'salud')
    assert entorno.aplicaciones_0018() == {'migrate': [CON_LOCK_TIMEOUT], 'salud': [CON_LOCK_TIMEOUT]}.get(falla, [])
    if falla in ('migrate', 'roles', 'lectura'):
        assert 'migrate contabilidad 0018_modulos_del_recorrido' in hecho.salida   # la orden que falta
    assert CLAVE_DUENO not in hecho.salida and 'postgresql://' not in hecho.salida


def test_el_entorno_de_cada_version_se_crea_con_copias(entorno):
    """UV_LINK_MODE=copy en `uv venv` y `uv pip sync`: con enlaces duros desde la caché de uv, el chown y el chmod de la
    versión nueva cambiaban también el dueño y los permisos de los archivos del .venv publicado que compartían inodo."""
    bien(entorno, 'publicada')
    bien(entorno, 'nueva')
    assert entorno.lineas('uv') == ['uv venv UV_LINK_MODE=copy', 'uv pip UV_LINK_MODE=copy'] * 2


def test_una_version_a_medias_se_borra_si_falla_su_entorno(entorno):
    """Si `uv pip sync` falla con el código y medio entorno ya en la carpeta, el despliegue para antes del volcado y de
    migrate, la carpeta se borra y la publicada sigue activa y atendiendo; --revertir no la ve."""
    bien(entorno, 'anterior')
    bien(entorno, 'publicada')
    (entorno.sim / 'uv-falla').touch()
    desde, antes = entorno.marca(), len(entorno.migrates())
    hecho = entorno.desplegar(entorno.commits['nueva'])
    assert hecho.returncode != 0, hecho.salida
    assert 'error: simulado' in hecho.salida and 'se borra' in hecho.salida and 'no quedó activa' in hecho.salida
    assert entorno.lineas()[desde:] == [] and entorno.migrates()[antes:] == []   # ni volcado ni migrate
    assert not list((entorno.base / 'releases').glob('*/.venv/lib/python3.12/site-packages/a-medias'))
    assert entorno.releases() == ['anterior', 'publicada'] and entorno.activa == entorno.ejecutando == 'publicada'
    (entorno.sim / 'uv-falla').unlink()
    assert entorno.desplegar('--revertir').returncode == 0
    assert entorno.activa == entorno.ejecutando == 'anterior'
