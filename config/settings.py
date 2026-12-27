"""
Configuración de FacturaPorAquí.

Los valores que dependen del entorno o son secretos se leen de variables de
entorno. En los servidores las define el EnvironmentFile de systemd
(/etc/facturaporaqui/<entorno>.env); en desarrollo se puede usar un archivo
.env en la raíz del proyecto o indicar otro con FPA_ENV_FILE (ver .env.ejemplo).
"""
import os
from pathlib import Path

import environ

BASE_DIR = Path(__file__).resolve().parent.parent

env = environ.Env()
_env_file = os.environ.get('FPA_ENV_FILE', str(BASE_DIR / '.env'))
if os.path.isfile(_env_file):
    environ.Env.read_env(_env_file)

FPA_ENTORNO = env('FPA_ENTORNO', default='desarrollo')
# Empresas (RUC) que pueden revisar el Complemento Contable mientras D9 está pendiente; vacío = nadie (core/suscripciones/reglas.py).
FPA_COMPLEMENTO_CONTABLE_REVISION = env.list('FPA_COMPLEMENTO_CONTABLE_REVISION', default=[])
# Piloto de «Configuración → Diseño de factura» (RUC, misma regla que la lista anterior); vacío = nadie lo ve y las facturas
# nuevas salen con el RIDE original (core/configuracion/diseno.py).
FPA_DISENO_FACTURA_PILOTO = env.list('FPA_DISENO_FACTURA_PILOTO', default=[])
# Piloto de «Configuración → Numeración» (pantalla única por establecimiento, punto y documento) y de «Traer establecimientos
# del SRI» (RUC separados por coma; «*» = todas). Vacío = nadie: el asistente, «Otros comprobantes» y «Locales y puntos»
# siguen como siempre (core/configuracion/numeracion.py).
FPA_NUMERACION_PILOTO = env.list('FPA_NUMERACION_PILOTO', default=[])
# Piloto del directorio de clientes compartido entre los RUC de un plan Multiempresa (RUC de la empresa TITULAR separados por
# coma; «*» = todos los grupos). Vacío = nadie: cada RUC sigue con sus propios clientes (core/pos/clientes_compartidos.py).
FPA_CLIENTES_COMPARTIDOS = env.list('FPA_CLIENTES_COMPARTIDOS', default=[])

SECRET_KEY = env('SECRET_KEY')
# Llaves Fernet de los secretos guardados en la base (core/tenancy/cifrado.py); la primera cifra, las demás descifran.
FPA_CLAVES_CIFRADO = env.list('FPA_CLAVES_CIFRADO', default=[])

DEBUG = env.bool('DEBUG', default=False)

ALLOWED_HOSTS = env.list('ALLOWED_HOSTS', default=['localhost', '127.0.0.1'] if DEBUG else [])

CSRF_TRUSTED_ORIGINS = env.list('CSRF_TRUSTED_ORIGINS', default=[])

DJANGO_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
]

THIRD_PARTY_APPS = [
    'widget_tweaks',
    'django_user_agents',
    'django_cleanup.apps.CleanupConfig',
]

LOCAL_APPS = [
    'core.tenancy',
    'core.security',
    'core.user',
    'core.login',
    'core.dashboard',
    'core.pos',
    'core.reports',
    'core.suscripciones',
    'core.configuracion',
    'core.cobros',
    'core.comprobantes',
    'core.importacion',
    'core.proformas',
    'core.adjuntos',
    'core.tributario',
    'core.contabilidad',
]

INSTALLED_APPS = DJANGO_APPS + LOCAL_APPS + THIRD_PARTY_APPS

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'core.tenancy.middleware.CompanyMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'core.suscripciones.middleware.PlanMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'crum.CurrentRequestUserMiddleware',
    'django_user_agents.middleware.UserAgentMiddleware',
]

ROOT_URLCONF = 'config.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'core.security.context_processors.site_settings',
                'core.security.context_processors.session_profile',
                'core.suscripciones.context_processors.plan',
                'core.configuracion.context_processors.configuracion',
                'core.configuracion.context_processors.puntos',
            ],
        },
    },
]

WSGI_APPLICATION = 'config.wsgi.application'

# Base de datos: PostgreSQL en los servidores; SQLite solo como respaldo local.
DATABASES = {
    'default': env.db('DATABASE_URL', default=f'sqlite:///{BASE_DIR / "db.sqlite3"}')
}
DATABASES['default']['CONN_MAX_AGE'] = env.int('DB_CONN_MAX_AGE', default=60)
DATABASES['default']['CONN_HEALTH_CHECKS'] = True
if DATABASES['default']['ENGINE'] == 'django.db.backends.postgresql':
    DATABASES['default'].setdefault('OPTIONS', {}).setdefault('connect_timeout', 5)

# Caché en base de datos: compartida entre procesos de Gunicorn (límite de
# intentos de inicio de sesión). Tabla creada con `manage.py createcachetable`.
CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.db.DatabaseCache',
        'LOCATION': 'fpa_cache',
    }
}

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator', 'OPTIONS': {'min_length': 10}},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

LANGUAGE_CODE = 'es-ec'

TIME_ZONE = 'America/Guayaquil'

USE_I18N = True

USE_TZ = True

STATIC_URL = '/static/'

STATICFILES_DIRS = [BASE_DIR / 'static']

STATIC_ROOT = env('STATIC_ROOT', default=str(BASE_DIR / 'staticfiles'))

# En los servidores (DEBUG=False) los estáticos llevan huella en el nombre; ver config/storage.py.
STORAGES = {
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': env('FPA_STATIC_STORAGE', default=(
        'django.contrib.staticfiles.storage.StaticFilesStorage' if DEBUG else 'config.storage.FPAStaticStorage'))},
}

# Archivos subidos: fuera de public_html y sin acceso para nginx. Se entregan
# solo a usuarios autenticados a través de core.security.views.files.
MEDIA_ROOT = env('FPA_ARCHIVOS', default=str(BASE_DIR / 'media'))

MEDIA_URL = '/media/'

# Opcional: prefijo de una ubicación `internal` de nginx para X-Accel-Redirect.
# Vacío = Django entrega el archivo (los servidores lo usan así: nginx no lee los datos).
FPA_X_ACCEL_PREFIX = env('FPA_X_ACCEL_PREFIX', default='')

DATA_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024

FILE_UPLOAD_PERMISSIONS = 0o640

# Sin setuid/setgid: el servicio corre con RestrictSUIDSGID=yes y el sistema
# rechazaría crear la carpeta («Operation not permitted»).
FILE_UPLOAD_DIRECTORY_PERMISSIONS = 0o750

LOGIN_REDIRECT_URL = '/dashboard/'

LOGOUT_REDIRECT_URL = '/login/'

LOGIN_URL = '/login/'

AUTH_USER_MODEL = 'user.User'

# Ingreso con usuario, correo o RUC/cédula (core/login/backends.py).
AUTHENTICATION_BACKENDS = ['core.login.backends.IdentifierBackend']

# Registro propio: horas de validez del enlace de confirmación y límite por IP.
FPA_REGISTRO_HORAS_ENLACE = env.int('FPA_REGISTRO_HORAS_ENLACE', default=72)

FPA_REGISTRO_MAX_POR_HORA = env.int('FPA_REGISTRO_MAX_POR_HORA', default=5)

# Límite de intentos fallidos de inicio de sesión por IP y usuario.
FPA_LOGIN_MAX_INTENTOS = env.int('FPA_LOGIN_MAX_INTENTOS', default=5)

FPA_LOGIN_BLOQUEO_SEGUNDOS = env.int('FPA_LOGIN_BLOQUEO_SEGUNDOS', default=900)

# Correo de la plataforma (notificaciones y recuperación de contraseña).
# En local: EMAIL_BACKEND=django.core.mail.backends.console.EmailBackend imprime los correos en la consola.
EMAIL_BACKEND = env('EMAIL_BACKEND', default='django.core.mail.backends.smtp.EmailBackend')

EMAIL_HOST = env('EMAIL_HOST', default='localhost')

EMAIL_PORT = env.int('EMAIL_PORT', default=587)

EMAIL_USE_TLS = env.bool('EMAIL_USE_TLS', default=True)

EMAIL_HOST_USER = env('EMAIL_HOST_USER', default='')

EMAIL_HOST_PASSWORD = env('EMAIL_HOST_PASSWORD', default='')

EMAIL_TIMEOUT = env.int('EMAIL_TIMEOUT', default=20)

DEFAULT_FROM_EMAIL = env('DEFAULT_FROM_EMAIL', default=EMAIL_HOST_USER or 'webmaster@localhost')

# Cobro de los planes con el Botón de Pagos de PayPhone. El token sale de
# «Solicitud de compañía» en PayPhone Developer; sin él el botón de pago queda
# deshabilitado (la plataforma puede activar planes a mano). El storeId es
# opcional: vacío = la tienda asociada al token.
PAYPHONE_TOKEN = env('PAYPHONE_TOKEN', default='')

PAYPHONE_STORE_ID = env('PAYPHONE_STORE_ID', default='')

PAYPHONE_API_BASE = env('PAYPHONE_API_BASE', default='https://pay.payphonetodoesposible.com')

PAYPHONE_TIMEOUT = env.int('PAYPHONE_TIMEOUT', default=25)

# Dirección pública de la aplicación para las URL de retorno (vacío = la de la petición).
FPA_URL_APP = env('FPA_URL_APP', default='')

# Buzón que recibe los avisos de pagos y las solicitudes de factura de la suscripción.
FPA_CORREO_FACTURACION = env('FPA_CORREO_FACTURACION', default='bill@facturaporaqui.com')

# RUC del proveedor del sistema de facturación electrónica: el SRI lo exige como campo adicional
# «RUC Proveedor» en cada comprobante (ficha técnica, Anexo 26; Res. NAC-DGERCGC26-00000027).
# Vacío: no se emite en Producción.
FPA_RUC_PROVEEDOR = env('FPA_RUC_PROVEEDOR', default='')
# Datos del proveedor que se imprimen junto al RUC Proveedor en el RIDE y en el ticket (sin teléfono).
# La dirección física NO se publica, por seguridad del proveedor: dejarla vacía.
FPA_PROVEEDOR_NOMBRE = env('FPA_PROVEEDOR_NOMBRE', default='FACTURAPORAQUI')
FPA_PROVEEDOR_EMAIL = env('FPA_PROVEEDOR_EMAIL', default='soporte@facturaporaqui.com')
FPA_PROVEEDOR_DIRECCION = env('FPA_PROVEEDOR_DIRECCION', default='')

# Sesiones y cookies. El JavaScript existente lee la cookie csrftoken, por eso
# CSRF_COOKIE_HTTPONLY queda en False.
SESSION_COOKIE_NAME = 'fpa_sesion'

SESSION_COOKIE_HTTPONLY = True

SESSION_COOKIE_SECURE = env.bool('SESSION_COOKIE_SECURE', default=not DEBUG)

CSRF_COOKIE_SECURE = env.bool('CSRF_COOKIE_SECURE', default=not DEBUG)

SESSION_COOKIE_AGE = env.int('SESSION_COOKIE_AGE', default=8 * 3600)

# Detrás de nginx (que fija X-Forwarded-Proto) y de Cloudflare.
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')

SECURE_HSTS_SECONDS = env.int('SECURE_HSTS_SECONDS', default=0)

SECURE_HSTS_INCLUDE_SUBDOMAINS = False

SECURE_CONTENT_TYPE_NOSNIFF = True

# PayPhone valida el dominio de origen: hace falta enviar el origen en
# peticiones a otros sitios (strict-origin-when-cross-origin lo hace en HTTPS).
SECURE_REFERRER_POLICY = 'strict-origin-when-cross-origin'

SECURE_CROSS_ORIGIN_OPENER_POLICY = 'same-origin-allow-popups'

X_FRAME_OPTIONS = 'DENY'

DEFAULT_AUTO_FIELD = 'django.db.models.AutoField'

GROUPS = {
    'client': 2
}

# Registros: a la consola (journald) y, si se define FPA_LOGS, a un archivo
# rotado por logrotate. Nunca se registran contraseñas, tokens ni claves.
FPA_LOGS = env('FPA_LOGS', default='')

LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'simple': {'format': '{asctime} {levelname} {name} {message}', 'style': '{'},
    },
    'handlers': {
        'console': {'class': 'logging.StreamHandler', 'formatter': 'simple'},
    },
    'root': {'handlers': ['console'], 'level': env('LOG_LEVEL', default='INFO')},
    'loggers': {
        'django.security': {'handlers': ['console'], 'level': 'WARNING', 'propagate': False},
        'weasyprint': {'level': 'WARNING'},
        'fontTools': {'level': 'WARNING'},
    },
}

if FPA_LOGS:
    LOGGING['handlers']['archivo'] = {
        'class': 'logging.handlers.WatchedFileHandler',
        'filename': os.path.join(FPA_LOGS, 'app.log'),
        'formatter': 'simple',
    }
    LOGGING['root']['handlers'].append('archivo')
    LOGGING['loggers']['django.security']['handlers'].append('archivo')
