"""deploy/scripts/roles-bd.sh: lo que hace con los archivos del entorno y con las contraseñas (C2E-4), sin base de datos.

El guion real, con la carpeta de los .env en tmp_path (FPA_ROLES_ETC) y las órdenes que tocarían el sistema simuladas en
PATH: `runuser` (ejecuta la orden), `systemctl` (anota el reinicio), `curl` (la salud: 200 salvo que el .env nombre al rol
de la aplicación y exista `app-no-arranca`), `sleep`, `install` (sin dueño) y un `psql` que hace de servidor mínimo:
guarda el verificador SCRAM que recibe en cada `create/alter role … password`, contesta quién es el dueño de la base, si
un rol existe y cuántas sesiones tiene, devuelve las faltas de `faltas` cuando recibe comprobar-privilegios.sql, y cuando
se conecta «como un rol» (variables PG*) comprueba la contraseña contra el verificador guardado, con el mismo cálculo que
PostgreSQL. Así se prueba que la contraseña que queda en los archivos es la que el servidor aceptaría, sin que la prueba
ni el guion la impriman. Lo que la separación hace en una base de verdad está en tests/test_zz_privilegios_bd_pg.py y en
el ensayo (entregas/facturaporaqui/ROLES-BASE-DE-DATOS.md)."""
import base64
import hashlib
import hmac
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / 'deploy' / 'scripts' / 'roles-bd.sh'
pytestmark = [
    pytest.mark.skipif(shutil.which('bash') is None or shutil.which('flock') is None, reason='Hacen falta bash y flock'),
    pytest.mark.skipif(not sys.platform.startswith('linux'), reason='roles-bd.sh usa GNU coreutils (stat -c, install, cp --preserve)'),
]
DUENO, APP = 'facturas', 'facturas_app'
CLAVE_DUENO = 'clave-ficticia-del-dueno'
URL_DUENO = f'postgres://{DUENO}:{CLAVE_DUENO}@127.0.0.1:5432/base_sim'

# Lo que PostgreSQL hace con una contraseña y un verificador SCRAM-SHA-256 (lo usa el psql simulado y la propia prueba).
SCRAM = r'''import base64, hashlib, hmac, sys
verificador, clave = open(sys.argv[1]).read().strip(), sys.argv[2]
cabecera, resto = verificador.split('$', 1)
vueltas_sal, claves = resto.split('$')
vueltas, sal = vueltas_sal.split(':')
salada = hashlib.pbkdf2_hmac('sha256', clave.encode(), base64.b64decode(sal), int(vueltas))
guardada = base64.b64encode(hashlib.sha256(hmac.new(salada, b'Client Key', 'sha256').digest()).digest()).decode()
sys.exit(0 if cabecera == 'SCRAM-SHA-256' and guardada == claves.split(':')[0] else 1)
'''

SIMULADAS = {
    'runuser': '[ "$1" = -u ] && shift 2\n[ "$1" = -- ] && shift\nexec "$@"',
    'systemctl': 'echo "$*" >> "$SIM/systemctl"\nexit 0',
    'sleep': 'exit 0',
    'install': 'args=()\nwhile [ $# -gt 0 ]; do case "$1" in -o|-g) shift 2;; *) args+=("$1"); shift;; esac; done\n'
               'exec {install} "${{args[@]}}"',
    # la salud: el servicio «arranca» salvo que el .env nombre al rol de la aplicación y exista app-no-arranca
    'curl': 'if grep -q "^DATABASE_URL=.*://' + APP + ':" "$SIM_ETC/pruebas.env" && [ -e "$SIM/app-no-arranca" ]; then printf 500; else printf 200; fi',
    'psql': r'''echo "psql $*" >> "$SIM/psql"
orden=""; base=""
while [ $# -gt 0 ]; do case "$1" in -c) orden="$2"; shift 2;; -d) base="$2"; shift 2;; *) shift;; esac; done
[ -n "$orden" ] || orden=$(cat)
if [ -n "${PGUSER:-}" ]; then   # conexión como un rol: la contraseña, contra su verificador
  if [ -e "$SIM/roles/$PGUSER" ] && python3 "$SIM/scram.py" "$SIM/roles/$PGUSER" "$PGPASSWORD"; then
    [ "$orden" = "select current_user" ] && echo "$PGUSER"; exit 0
  fi
  echo "psql: error: FATAL:  password authentication failed for user \"$PGUSER\"" >&2; exit 2
fi
case "$orden" in
  *"comprobar-privilegios.sql:"*) echo comprobar >> "$SIM/hechos"; [ -e "$SIM/faltas" ] && cat "$SIM/faltas" ;;
  *"retirar-privilegios.sql:"*) echo "retirar $base" >> "$SIM/hechos" ;;
  *"privilegios.sql:"*) echo privilegios >> "$SIM/hechos" ;;
  *"pg_get_userbyid(datdba)"*) cat "$SIM/dueno" ;;
  "select count(*) from pg_roles where rolname = '"*) r=${orden##*= \'}; [ -e "$SIM/roles/${r%\'}" ] && echo 1 || echo 0 ;;
  *"from pg_stat_activity"*) cat "$SIM/sesiones" 2>/dev/null || echo 0 ;;
  "select oid from pg_roles"*) echo 16400 ;;
  "select d.datname from pg_database d"*) cat "$SIM/bases" 2>/dev/null || echo base_sim ;;
  "select string_agg(d.datname"*) cat "$SIM/bases-cerradas" 2>/dev/null || true ;;
  "create role "*|"alter role "*) echo "${orden%% *} role" >> "$SIM/hechos"
     rol=$(printf '%s' "$orden" | sed -n 's/^[a-z]* role "\([a-z_]*\)" .*/\1/p')
     printf '%s' "$orden" | sed -n "s/.* password '\(SCRAM-SHA-256[^']*\)';$/\1/p" > "$SIM/roles/$rol"
     [ -s "$SIM/roles/$rol" ] || { echo "psql simulado: sin verificador SCRAM" >&2; exit 3; } ;;
  "drop role "*) echo "drop role" >> "$SIM/hechos"; r=${orden#drop role \"}; rm -f "$SIM/roles/${r%\"}" ;;
  *) echo "psql simulado: orden no prevista: $orden" >&2; exit 3 ;;
esac
exit 0''',
}


def verificador(clave):
    sal = os.urandom(16)
    salada = hashlib.pbkdf2_hmac('sha256', clave.encode(), sal, 4096)
    b64 = lambda b: base64.b64encode(b).decode()   # noqa: E731
    guardada = hashlib.sha256(hmac.new(salada, b'Client Key', 'sha256').digest()).digest()
    return f"SCRAM-SHA-256$4096:{b64(sal)}${b64(guardada)}:{b64(hmac.new(salada, b'Server Key', 'sha256').digest())}"


class Entorno:

    def __init__(self, raiz, comilla=''):
        self.raiz, self.etc, self.sim = raiz, raiz / 'etc', raiz / 'sim'
        for carpeta in ('bin', 'etc', 'sim', 'sim/roles'):
            (raiz / carpeta).mkdir()
        for nombre, cuerpo in SIMULADAS.items():
            cuerpo = cuerpo.format(install=shutil.which('install')) if nombre == 'install' else cuerpo
            ruta = raiz / 'bin' / nombre
            ruta.write_text(f'#!/bin/bash\n{cuerpo}\n')
            ruta.chmod(0o755)
        (self.sim / 'scram.py').write_text(SCRAM)
        (self.sim / 'dueno').write_text(DUENO + '\n')
        (self.sim / 'roles' / DUENO).write_text(verificador(CLAVE_DUENO))
        self.env = self.etc / 'pruebas.env'
        self.original = (f'FPA_PUERTO=8999\nALLOWED_HOSTS=pruebas.example.test,otro.example.test\n'
                         f'DATABASE_URL={comilla}{URL_DUENO}{comilla}\nSECRET_KEY=sin-valor\n# DATABASE_URL=postgres://comentada\n')
        self.env.write_text(self.original)
        self.env.chmod(0o640)
        self.entorno = {'PATH': f'{raiz}/bin:{os.environ.get("PATH", "/usr/bin:/bin")}', 'HOME': str(raiz), 'LC_ALL': 'C',
                        'SIM': str(self.sim), 'SIM_ETC': str(self.etc), 'FPA_ROLES_ETC': str(self.etc), 'FPA_ROLES_ESPERA': '2'}

    def ejecutar(self, *modo):
        hecho = subprocess.run(['bash', str(SCRIPT), 'pruebas', *modo], env=self.entorno, capture_output=True, text=True, timeout=120)
        hecho.salida = hecho.stdout + hecho.stderr
        # nunca una URL ni una contraseña por pantalla, ni en la línea de órdenes de psql
        ordenes = (self.sim / 'psql').read_text() if (self.sim / 'psql').exists() else ''
        for texto in (hecho.salida, ordenes):
            assert '://' not in texto and CLAVE_DUENO not in texto, texto
            assert all(clave not in texto for clave in self.claves().values())
        return hecho

    def bien(self, *modo):
        hecho = self.ejecutar(*modo)
        assert hecho.returncode == 0, hecho.salida
        return hecho

    def archivos(self):
        """{nombre: permisos} de la carpeta de los .env."""
        return {ruta.name: stat.S_IMODE(ruta.stat().st_mode) for ruta in sorted(self.etc.iterdir())}

    def url(self, nombre, variable=None):
        texto = (self.etc / nombre).read_text()
        if variable is None:
            return texto.strip()
        lineas = [linea for linea in texto.splitlines() if linea.startswith(variable + '=')]
        assert len(lineas) == 1, lineas
        return lineas[0].split('=', 1)[1].strip('\'"')

    def claves(self):
        """Las contraseñas que hay ahora en los archivos, por archivo (para comprobar que no salen por ningún lado)."""
        claves = {}
        for ruta in self.etc.iterdir():
            for linea in ruta.read_text().splitlines():
                if '://' in linea and not linea.startswith('#'):
                    clave = urlsplit(linea.split('=', 1)[-1].strip('\'"')).password
                    if clave and clave != CLAVE_DUENO:
                        claves[ruta.name] = clave
        return claves

    def entra(self, url):
        """¿Aceptaría el servidor esa URL? (la contraseña, contra el verificador que recibió)."""
        u = urlsplit(url)
        guardado = self.sim / 'roles' / u.username
        return guardado.exists() and subprocess.run([sys.executable, str(self.sim / 'scram.py'), str(guardado), u.password]).returncode == 0

    def hechos(self):
        ruta = self.sim / 'hechos'
        return ruta.read_text().split('\n')[:-1] if ruta.exists() else []

    def reinicios(self):
        ruta = self.sim / 'systemctl'
        return ruta.read_text().splitlines() if ruta.exists() else []


@pytest.fixture
def entorno(tmp_path):
    return Entorno(tmp_path)


def test_sin_modo_solo_mira(entorno):
    hecho = entorno.bien()
    assert 'estado: un-solo-rol' in hecho.salida and 'RESULTADO DEL ENSAYO: un solo rol' in hecho.salida
    assert entorno.archivos() == {'pruebas.env': 0o640} and entorno.env.read_text() == entorno.original
    assert entorno.hechos() == [] and entorno.reinicios() == [] and not (entorno.sim / 'roles' / APP).exists()


@pytest.mark.parametrize('comilla', ['', "'", '"'])
def test_preparar_cambiar_rotar_y_deshacer(tmp_path, comilla):
    """El recorrido entero. En cada paso: qué archivos hay y con qué permisos, qué URL lleva cada uno, que el servidor
    aceptaría esas URL (y ya no las anteriores) y que el .env solo cambia en su línea DATABASE_URL."""
    entorno = Entorno(tmp_path, comilla)
    # preparar: rol nuevo, privilegios, comprobación; el .env no se toca
    hecho = entorno.bien('--preparar')
    assert 'RESULTADO: preparado' in hecho.salida and 'comprobación de privilegios: 0 faltas' in hecho.salida
    assert entorno.archivos() == {'pruebas.env': 0o640, 'pruebas.migraciones.env': 0o600, 'pruebas.rol-app.url': 0o600}
    assert entorno.env.read_text() == entorno.original
    assert (entorno.etc / 'pruebas.migraciones.env').read_text() == f'FPA_DATABASE_URL_MIGRACIONES={URL_DUENO}\n'
    url_app = entorno.url('pruebas.rol-app.url')
    u = urlsplit(url_app)
    assert (u.scheme, u.username, u.hostname, u.port, u.path) == ('postgres', APP, '127.0.0.1', 5432, '/base_sim')
    assert len(u.password) >= 40 and u.password != CLAVE_DUENO and entorno.entra(url_app) and entorno.entra(URL_DUENO)
    assert entorno.hechos() == ['create role', 'privilegios', 'comprobar'] and entorno.reinicios() == []
    assert entorno.bien().salida.count('estado: preparado') == 1

    # preparar otra vez: conserva el rol y su URL
    entorno.bien('--preparar')
    assert entorno.url('pruebas.rol-app.url') == url_app and 'create role' not in entorno.hechos()[3:]

    # cambiar: solo la línea DATABASE_URL, mismos permisos, copia 0600 de lo anterior, un reinicio
    hecho = entorno.bien('--cambiar')
    assert 'RESULTADO: cambiado' in hecho.salida and 'salud: /login/ → 200' in hecho.salida
    assert entorno.env.read_text() == entorno.original.replace(URL_DUENO, url_app)
    copias = [nombre for nombre in entorno.archivos() if nombre.startswith('pruebas.env.antes-de-roles-')]
    assert len(copias) == 1 and (entorno.etc / copias[0]).read_text() == entorno.original
    assert entorno.archivos() == {'pruebas.env': 0o640, copias[0]: 0o600, 'pruebas.migraciones.env': 0o600}
    assert entorno.reinicios() == ['restart facturaporaqui@pruebas.service']
    assert 'estado: cambiado' in entorno.bien().salida
    assert 'Ya está cambiado' in entorno.bien('--cambiar').salida and len(entorno.reinicios()) == 1

    # rotar: contraseña nueva del dueño; la anterior deja de valer; sin copias con la anterior; sin reinicio
    hecho = entorno.bien('--rotar')
    assert 'la contraseña anterior ya no entra' in hecho.salida and 'RESULTADO: contraseña de facturas rotada' in hecho.salida
    url_dueno = entorno.url('pruebas.migraciones.env', 'FPA_DATABASE_URL_MIGRACIONES')
    assert urlsplit(url_dueno).username == DUENO and urlsplit(url_dueno).password not in (CLAVE_DUENO, u.password)
    assert entorno.entra(url_dueno) and not entorno.entra(URL_DUENO) and entorno.entra(url_app)
    assert entorno.archivos() == {'pruebas.env': 0o640, 'pruebas.migraciones.env': 0o600}
    assert entorno.env.read_text() == entorno.original.replace(URL_DUENO, url_app) and len(entorno.reinicios()) == 1

    # deshacer: el .env vuelve a nombrar al dueño (con su contraseña de ahora), el rol nuevo desaparece y no queda ningún archivo
    hecho = entorno.bien('--deshacer')
    assert 'RESULTADO: un solo rol' in hecho.salida
    assert entorno.env.read_text() == entorno.original.replace(URL_DUENO, url_dueno)
    assert entorno.archivos() == {'pruebas.env': 0o640} and len(entorno.reinicios()) == 2
    assert not (entorno.sim / 'roles' / APP).exists() and entorno.hechos()[-2:] == ['retirar base_sim', 'drop role']
    assert 'estado: un-solo-rol' in entorno.bien().salida


def test_cambiar_con_el_servicio_que_no_arranca_repone_el_env(entorno):
    """Si tras el cambio /login/ no responde, el .env vuelve a ser el de antes (byte a byte, mismos permisos), se
    reinicia otra vez, no queda copia, y el estado sigue «preparado» para repetirlo o deshacerlo."""
    entorno.bien('--preparar')
    (entorno.sim / 'app-no-arranca').touch()
    hecho = entorno.ejecutar('--cambiar')
    assert hecho.returncode == 1, hecho.salida
    assert 'FALLO de salud: se repone' in hecho.salida and 'repuesto: el servicio atiende otra vez como antes' in hecho.salida
    assert entorno.env.read_text() == entorno.original
    assert entorno.archivos() == {'pruebas.env': 0o640, 'pruebas.migraciones.env': 0o600, 'pruebas.rol-app.url': 0o600}
    assert len(entorno.reinicios()) == 2 and 'estado: preparado' in entorno.bien().salida

    (entorno.sim / 'app-no-arranca').unlink()
    assert 'RESULTADO: cambiado' in entorno.bien('--cambiar').salida


def test_no_se_cambia_sin_preparar_ni_con_faltas(entorno):
    hecho = entorno.ejecutar('--cambiar')
    assert hecho.returncode == 1 and 'antes hay que preparar' in hecho.salida and entorno.env.read_text() == entorno.original

    # preparar con una falta: se detiene sin escribir el archivo de migraciones (sigue «un solo rol») y se puede deshacer
    (entorno.sim / 'faltas').write_text('tabla pos_sale: el rol de la aplicación tiene TRUNCATE\n')
    hecho = entorno.ejecutar('--preparar')
    assert hecho.returncode == 1 and 'comprobación de privilegios: 1 falta(s)' in hecho.salida
    assert '    tabla pos_sale: el rol de la aplicación tiene TRUNCATE' in hecho.salida
    assert 'pruebas.migraciones.env' not in entorno.archivos() and 'estado: un-solo-rol' in entorno.bien().salida
    assert entorno.env.read_text() == entorno.original

    # y una falta que aparece después de preparar tampoco deja cambiar
    (entorno.sim / 'faltas').unlink()
    entorno.bien('--preparar')
    (entorno.sim / 'faltas').write_text('base base_sim: PUBLIC tiene TEMPORARY\n')
    hecho = entorno.ejecutar('--cambiar')
    assert hecho.returncode == 1 and 'con faltas no se cambia' in hecho.salida
    assert entorno.env.read_text() == entorno.original and entorno.reinicios() == []

    entorno.bien('--deshacer')
    assert entorno.archivos() == {'pruebas.env': 0o640} and not (entorno.sim / 'roles' / APP).exists()
    assert entorno.env.read_text() == entorno.original and entorno.reinicios() == []   # nada que reiniciar: nunca se cambió


def test_rotar_solo_despues_de_cambiar_y_sin_sesiones_del_dueno(entorno):
    entorno.bien('--preparar')
    hecho = entorno.ejecutar('--rotar')
    assert hecho.returncode == 1 and 'solo se rota después de cambiar' in hecho.salida and entorno.entra(URL_DUENO)
    entorno.bien('--cambiar')
    (entorno.sim / 'sesiones').write_text('1\n')   # p. ej. un migrate en curso con el dueño
    hecho = entorno.ejecutar('--rotar')
    assert hecho.returncode == 1 and 'sesión(es) abiertas como facturas' in hecho.salida and entorno.entra(URL_DUENO)
    assert entorno.url('pruebas.migraciones.env', 'FPA_DATABASE_URL_MIGRACIONES') == URL_DUENO
    (entorno.sim / 'sesiones').write_text('0\n')
    entorno.bien('--rotar')
    assert not entorno.entra(URL_DUENO)


def test_deshacer_espera_a_que_no_queden_sesiones_del_rol_de_la_aplicacion(entorno):
    """Con una tarea que arrancó antes todavía conectada como el rol de la aplicación, la aplicación vuelve al dueño pero
    el rol no se borra: sale con error y se repite después."""
    entorno.bien('--preparar')
    entorno.bien('--cambiar')
    (entorno.sim / 'sesiones').write_text('1\n')
    hecho = entorno.ejecutar('--deshacer')
    assert hecho.returncode == 1 and 'repite --deshacer cuando terminen' in hecho.salida
    assert entorno.env.read_text() == entorno.original and (entorno.sim / 'roles' / APP).exists()
    assert 'pruebas.migraciones.env' in entorno.archivos() and 'estado: preparado' in entorno.bien().salida
    (entorno.sim / 'sesiones').write_text('0\n')
    entorno.bien('--deshacer')
    assert not (entorno.sim / 'roles' / APP).exists() and 'pruebas.migraciones.env' not in entorno.archivos()


def test_deshacer_retira_lo_concedido_en_cada_base_tambien_la_que_deja_restaurar(entorno):
    """restaurar.sh deja la base anterior como <base>_fallida_<fecha>, con un guion en el nombre y con lo concedido al
    rol: --deshacer lo retira también ahí (si no, DROP ROLE fallaría) y no tropieza con el nombre. Si alguna de esas
    bases no admite conexiones, se niega antes de tocar nada."""
    entorno.bien('--preparar')
    entorno.bien('--cambiar')
    fallida = 'base_sim_fallida_20261117-080740'
    (entorno.sim / 'bases').write_text(f'base_sim\n{fallida}\n')
    (entorno.sim / 'bases-cerradas').write_text('base_sim_cerrada\n')
    antes = entorno.env.read_text()
    hecho = entorno.ejecutar('--deshacer')
    assert hecho.returncode == 1 and 'bases que no admiten conexiones (base_sim_cerrada). No se cambió nada.' in hecho.salida
    assert entorno.env.read_text() == antes and len(entorno.reinicios()) == 1 and (entorno.sim / 'roles' / APP).exists()

    (entorno.sim / 'bases-cerradas').unlink()
    hecho = entorno.bien('--deshacer')
    assert entorno.hechos()[-3:] == ['retirar base_sim', f'retirar {fallida}', 'drop role']
    assert f'  {fallida}: retirado lo concedido a {APP}' in hecho.salida
    assert entorno.archivos() == {'pruebas.env': 0o640} and entorno.env.read_text() == entorno.original


@pytest.mark.parametrize('modo', ['--ensayo', '--preparar', '--cambiar', '--rotar', '--deshacer'])
def test_no_toca_nada_si_no_reconoce_el_estado(entorno, modo):
    """Dos líneas DATABASE_URL (systemd tomaría la última y el volcado diario la primera), o un archivo de migraciones
    que nombra a otro rol que el dueño de la base: se niega en cualquier modo."""
    con_dos = entorno.original + 'DATABASE_URL=postgres://otra:clave-de-otra@127.0.0.1:5432/base_sim\n'
    entorno.env.write_text(con_dos)
    hecho = subprocess.run(['bash', str(SCRIPT), 'pruebas', modo], env=entorno.entorno, capture_output=True, text=True, timeout=60)
    assert hecho.returncode != 0 and 'se esperaba una línea DATABASE_URL= y hay 2' in hecho.stdout + hecho.stderr
    assert entorno.env.read_text() == con_dos and entorno.hechos() == [] and entorno.reinicios() == []

    entorno.env.write_text(entorno.original)
    (entorno.etc / 'pruebas.migraciones.env').write_text('FPA_DATABASE_URL_MIGRACIONES=postgres://otro:clave-de-otro@127.0.0.1:5432/base_sim\n')
    hecho = subprocess.run(['bash', str(SCRIPT), 'pruebas', modo], env=entorno.entorno, capture_output=True, text=True, timeout=60)
    assert hecho.returncode == 1 and 'estado: desconocido' in hecho.stdout and 'No se cambió nada' in hecho.stdout
    assert entorno.env.read_text() == entorno.original and entorno.hechos() == [] and entorno.reinicios() == []


def test_entorno_y_modo_no_validos(entorno):
    for args in (['../etc/passwd'], ['pruebas', '--borrar'], ['otro']):
        hecho = subprocess.run(['bash', str(SCRIPT), *args], env=entorno.entorno, capture_output=True, text=True, timeout=60)
        assert hecho.returncode != 0 and entorno.hechos() == []
