"""Páginas del recorrido contable: plan de cuentas (configurar o importar) → cómo empezar, corte, saldos y auxiliares →
revisar y confirmar la apertura → asiento inicial, diario, mayor y balance → operación posterior (asiento manual y cobro de
la cartera inicial). Son «pantallas funcionales» (el diseño lo hace Codex después): cada una pinta su plantilla y su
JavaScript habla con la API de /contabilidad/api/ con el cliente común (static/contabilidad/js/api.js).

Una sola vista, `PaginaContable`, y una fila de `PAGINAS` por página. La fila decide todo lo compartido: la URL, el nombre
de la ruta (`contabilidad_pagina_<codigo>`), la plantilla (`contabilidad/<codigo>.html`), su JavaScript
(`contabilidad/js/<codigo>.js`), el módulo del menú al que pertenece (migas y resaltado), el permiso para abrirla y las
funciones del contrato de capacidades cuyo estado recibe la página. El paquete de cada pantalla solo rellena SU plantilla y
SU JavaScript: no edita este archivo, ni urls.py, ni la plantilla base.

Quién entra no lo decide esto: `/contabilidad/` lo cierra PlanMiddleware (complemento y plan pagado; con el plan vencido la
página abre en solo consulta) y aquí solo se mira el permiso del rol. La página responde 200 también con la empresa vacía
(sin plan de cuentas, sin inicio contable, sin apertura) y con la función todavía en construcción o con datos por
completar: lo que falta lo dice `pagina.funciones`, y los datos, la API."""
import uuid
from dataclasses import dataclass

from django.urls import path
from django.views.generic import TemplateView

from core.contabilidad import auxiliares
from core.contabilidad import capacidades as cap
from core.contabilidad import lectura_tabular, respaldos
from core.security.menu import ESTRUCTURA
from core.security.mixins import GroupPermissionMixin
from core.tenancy.pestanas import empresa_cambiada

API = '/contabilidad/api/'
MB = 1024 * 1024


def _tabla(max_bytes, max_filas):
    return {'bytes': max_bytes, 'filas': max_filas, 'extensiones': ['.csv', '.xlsx'],
            'texto': f'CSV (UTF-8) o XLSX, hasta {max_bytes // MB} MB y ' + f'{max_filas:,}'.replace(',', ' ') + ' filas.'}


# Lo que la interfaz anuncia y comprueba antes de enviar un archivo (el servidor lo vuelve a comprobar todo). `tabla`: el
# plan de cuentas y los saldos de la apertura; `auxiliares`: la importación de auxiliares, con el límite que fije P1 en
# auxiliares.py. `peticion` es el tope de nginx por petición: por encima responde un 413 en HTML, que el cliente común
# convierte en un aviso.
LIMITES = {
    'tabla': _tabla(lectura_tabular.MAX_BYTES, lectura_tabular.MAX_FILAS),
    'auxiliares': _tabla(auxiliares.MAX_BYTES, auxiliares.MAX_FILAS),
    'respaldo': {'bytes': respaldos.MAX_BYTES, 'extensiones': ['.pdf', '.jpg', '.jpeg', '.png', '.xlsx', '.csv'],
                 'texto': f'PDF, JPG, PNG, XLSX o CSV, hasta {respaldos.MAX_BYTES // MB} MB.'},
    'peticion': {'bytes': 10 * MB},
}


@dataclass(frozen=True)
class Pagina:
    codigo: str        # plantilla contabilidad/<codigo>.html, JS contabilidad/js/<codigo>.js, ruta contabilidad_pagina_<codigo>
    ruta: str          # bajo /contabilidad/, sin `api/`, `exportar/` ni `descargar/` (así, cerrada, redirige con su aviso)
    titulo: str
    modulo: str        # URL del módulo del menú del que cuelga (core/security/menu.py, MODULOS_DEL_RECORRIDO)
    permiso: object    # codename, tupla si basta uno o cap.TODOS(...) si hacen falta todos, para abrirla
    funciones: tuple   # funciones del contrato de capacidades que la página recibe resueltas; la primera es la suya
    paquete: str       # quién rellena su plantilla y su JavaScript

    @property
    def url(self):
        """La URL de la página; con parámetro, la plantilla `…/{id}/` que el cliente rellena."""
        return '/contabilidad/' + self.ruta.replace('<int:pk>', '{id}')

    @property
    def nombre(self):
        return f'contabilidad_pagina_{self.codigo}'

    @property
    def plantilla(self):
        return f'contabilidad/{self.codigo}.html'


INICIO, CUENTAS, APERTURA = '/contabilidad/inicio/', '/contabilidad/cuentas/', '/contabilidad/apertura/'
DIARIO, MAYOR, BALANCE = '/contabilidad/diario/', '/contabilidad/mayor/', '/contabilidad/balance/'

PAGINAS = (
    Pagina('inicio', 'inicio/', 'Inicio contable', INICIO, ('view_kardex', 'view_revision', 'view_cuenta'), ('inicio',), 'U3'),
    Pagina('cuentas', 'cuentas/', 'Plan de cuentas', CUENTAS, 'view_cuenta', ('plan_cuentas', 'importar_cuentas'), 'U1'),
    Pagina('cuentas_importar', 'cuentas/importar/', 'Importar el plan de cuentas', CUENTAS, 'add_cuenta',
           ('importar_cuentas', 'plan_cuentas'), 'U1'),
    Pagina('apertura', 'apertura/', 'Apertura contable', APERTURA, 'view_apertura',
           ('apertura', 'cartera_inicial', 'historico', 'plan_cuentas'), 'U2'),
    Pagina('cartera', 'apertura/cartera/', 'Cartera inicial', APERTURA, 'view_apertura', ('cartera_inicial', 'apertura'), 'U4'),
    Pagina('historico', 'apertura/historico/', 'Documentos anteriores al corte', APERTURA,
           cap.TODOS('view_apertura', 'view_documentoimportado'),
           ('historico', 'apertura'), 'U6'),
    Pagina('diario', 'diario/', 'Libro diario', DIARIO, 'view_asiento', ('diario_mayor', 'asientos_manuales'), 'U3'),
    Pagina('asiento', 'diario/<int:pk>/', 'Asiento', DIARIO, 'view_asiento', ('diario_mayor', 'asientos_manuales'), 'U3'),
    Pagina('mayor', 'mayor/', 'Libro mayor', MAYOR, 'view_asiento', ('diario_mayor',), 'U5'),
    Pagina('balance', 'balance/', 'Balance de comprobación', BALANCE, 'view_asiento', ('diario_mayor',), 'U5'),
    Pagina('asientos', 'asientos/', 'Asientos manuales', DIARIO, 'view_asiento', ('asientos_manuales', 'diario_mayor'), 'U5'),
    Pagina('asiento_nuevo', 'asientos/nuevo/', 'Nuevo asiento', DIARIO, 'view_asiento',
           ('asientos_manuales', 'diario_mayor'), 'U5'),
)
POR_CODIGO = {pagina.codigo: pagina for pagina in PAGINAS}
URLS = {pagina.codigo: pagina.url for pagina in PAGINAS}
# Nombre visible de cada módulo del menú (el de core/security/menu.py), para las migas.
NOMBRE_DEL_MODULO = {url: nombre for _, _, _, modulos in ESTRUCTURA for url, nombre, _ in modulos}


class PaginaContable(GroupPermissionMixin, TemplateView):
    """Una página del recorrido (`pagina`: su fila de PAGINAS). Solo GET; nunca guarda nada: todo envío va a la API."""
    pagina = None

    def has_access(self, group):
        return cap.tiene(self.request, self.pagina.permiso)

    def get_group_module(self, group):
        # Por URL, no por permiso: `view_asiento` cuelga de tres módulos y el mixin tomaría el primero.
        return group.groupmodule_set.filter(module__url=self.pagina.modulo).first()

    def get_template_names(self):
        return [self.pagina.plantilla]

    def get_context_data(self, **kwargs):
        contexto = super().get_context_data(**kwargs)
        request, pagina = self.request, self.pagina
        licencia = cap.licencia(request)
        funciones = {codigo: cap.estado_de(request, codigo) for codigo in pagina.funciones}
        contexto.update({
            'title': pagina.titulo,
            'pagina': {
                'codigo': pagina.codigo, 'titulo': pagina.titulo, 'empresa': request.company.pk, 'api': API,
                # Parámetros de la ruta (`id` del asiento en /contabilidad/diario/<id>/).
                'parametros': {'id': kwargs['pk']} if 'pk' in kwargs else {},
                'paginas': URLS, 'licencia': licencia, 'funciones': funciones,
                'acceso': funciones[pagina.funciones[0]],
                # Una clave de envío para el primer formulario de la página; el cliente genera las siguientes.
                'clave_sugerida': uuid.uuid4().hex, 'limites': LIMITES,
            },
            'clase': 'fp-' + pagina.codigo.replace('_', '-'),
            'modulo': {'url': pagina.modulo, 'nombre': NOMBRE_DEL_MODULO[pagina.modulo]},
            # Las otras páginas del mismo módulo del menú que el rol puede abrir (las subpáginas no tienen entrada propia).
            'hermanas': [{'codigo': otra.codigo, 'titulo': otra.titulo, 'url': otra.url, 'actual': otra is pagina}
                         for otra in PAGINAS if otra.modulo == pagina.modulo and '<' not in otra.ruta
                         and cap.tiene(request, otra.permiso)],
            'licencia': licencia, 'acceso': funciones[pagina.funciones[0]],
            'empresa_cambiada': empresa_cambiada(request),
        })
        return contexto


# Las rutas de página, ya publicadas: core/contabilidad/urls.py las suma.
RUTAS = [path(pagina.ruta, PaginaContable.as_view(pagina=pagina), name=pagina.nombre) for pagina in PAGINAS]
