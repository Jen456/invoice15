/* Lógica sin DOM de las pantallas «Inicio contable», «Libro diario» y «Asiento» (recorrido contable, paquete U3): las rutas
   de la API que consumen, los nombres de tipos y estados, qué asiento admite el botón «Reversar», qué se envía al
   reversar, la consulta del diario (desde la URL y desde el formulario), los enlaces al mayor, al balance y al origen de un
   asiento, y los pasos de la puesta en marcha que pinta el inicio. La usan inicio.js, diario.js y asiento.js
   (`window.FpLibro`); con Node la prueba tests/frontend/libro.test.cjs.

   Aquí no hay ninguna regla del libro: las decide el servidor (core/contabilidad/diario.py y, el reverso, la ruta de P6).
   Lo que se calcula aquí es presentación o la forma del envío; ante la duda se envía y se pinta lo que responda. */
(function (global, fabrica) {
    'use strict';
    const modulo = fabrica();
    if (typeof module === 'object' && module && module.exports) {
        module.exports = modulo;
        return;
    }
    global.FpLibro = modulo;
}(typeof window !== 'undefined' ? window : globalThis, function () {
    'use strict';

    // Rutas de la API (bajo /contabilidad/api/). `reversar` es la de P6 (vistas_asientos.py, contabilidad_diario_reversar):
    // las comprueba tests/test_pagina_diario.py contra las URL del servidor.
    const RUTAS = {
        inicio: 'inicio/',
        diario: 'diario/',
        asiento: 'diario/{id}/',
        integridad: 'integridad/',
        reversar: 'diario/{id}/reversar/',
        cuentas: 'cuentas/'
    };
    // Los de core/contabilidad/modelos_libro.py (TIPOS_ASIENTO), en su orden.
    const TIPOS = {apertura: 'Apertura', origen: 'De un documento', manual: 'Manual', ajuste: 'Ajuste', reverso: 'Reverso',
        cierre: 'Cierre', historico: 'Histórico'};
    // `estado` de un asiento en GET diario/ (vistas_diario._estado).
    const ESTADOS = {vigente: 'Vigente', reversado: 'Reversado', reverso: 'Reverso'};
    // Regla 9 de la especificación del bloque 3 (y la de `no_reversable` de P6): solo estos tipos, vigentes y sin origen.
    const REVERSABLES = ['manual', 'historico', 'ajuste'];
    // Lo que dice el origen de un asiento, por su tipo. Uno que no esté aquí se muestra con su código.
    const ORIGENES = {apertura: 'Apertura contable', aplicacion_auxiliar: 'Cobro o pago de la cartera inicial'};
    // Página del recorrido donde vive el origen (fp.paginaUrl).
    const PAGINA_DEL_ORIGEN = {apertura: 'apertura', aplicacion_auxiliar: 'cartera'};
    // Asientos por página del diario (la API admite de 1 a 500).
    const POR_PAGINA = 50;
    // Los filtros del diario que se leen de la URL y se envían a la API (vistas_diario._filtros).
    const FILTROS = ['desde', 'hasta', 'tipo', 'cuenta', 'origen_tipo', 'origen_id', 'pagina'];
    const COMPROBACIONES = {
        cuadre: 'Cada asiento cuadra (debe = haber)',
        numeracion: 'La numeración no tiene saltos ni repetidos',
        huellas: 'Las huellas de los asientos están intactas',
        acumulados: 'Los saldos acumulados por mes coinciden con las líneas',
        acumulados_por_tipo: 'Los acumulados por tipo de asiento coinciden',
        apertura_unica: 'Hay una sola apertura vigente',
        sellados: 'Los asientos están sellados'
    };

    function ruta(nombre, id) {
        const plantilla = RUTAS[nombre];
        if (!plantilla) throw new Error('Ruta desconocida: ' + nombre);
        if (plantilla.indexOf('{id}') === -1) return plantilla;
        if (id === null || id === undefined || id === '') throw new Error('La ruta ' + nombre + ' necesita un id');
        return plantilla.replace('{id}', encodeURIComponent(id));
    }

    function plural(n, uno, varios) {
        return n + ' ' + (n === 1 ? uno : varios);
    }

    // ---------------------------------------------------------------- el asiento

    function tipoDe(asiento) {
        return TIPOS[asiento.tipo] || asiento.tipo;
    }

    function estadoDe(asiento) {
        return ESTADOS[asiento.estado] || asiento.estado;
    }

    /* El asiento admite «Reversar» desde el diario: vigente, de tipo manual, histórico o ajuste y sin origen. Lo mismo que
       decide la ruta del reverso (409 `no_reversable` o `ya_reversado` en lo demás). */
    function reversable(asiento) {
        return !!asiento && asiento.estado === 'vigente' && REVERSABLES.indexOf(asiento.tipo) !== -1 && asiento.origen === null;
    }

    /* El botón se pinta solo si el rol puede reversar (acción `reversar` de la función `asientos_manuales`, ya con licencia
       y plan) y el asiento lo admite. */
    function puedeReversar(funciones, asiento) {
        const f = funciones && funciones.asientos_manuales;
        return !!(f && f.acciones && f.acciones.reversar) && reversable(asiento);
    }

    /* Lo que pinta la sección «Corregir este asiento» de la ficha: `{boton, texto}`. `boton`: el botón «Reversar»
       (`puedeReversar`). `texto`: por qué no, si el rol puede reversar y este asiento no lo admite; el texto «en
       construcción» de la función, si todavía no está (P6 sin unir) y el asiento lo admitiría; null en lo demás (Consulta,
       plan vencido: ni botón ni explicación). La sección se oculta sin botón ni texto. asiento.js solo aplica esto. */
    function accionesDeLaFicha(funciones, asiento) {
        const f = (funciones && funciones.asientos_manuales) || {};
        const reversar = !!(f.acciones && f.acciones.reversar);
        const boton = puedeReversar(funciones, asiento);
        let texto = null;
        if (reversar && !boton) texto = porQueNoSeReversa(asiento);
        else if (!reversar && reversable(asiento) && f.estado === 'modulo_pendiente') texto = f.texto || null;
        return {boton: boton, texto: texto || null};
    }

    /* Por qué un asiento no se reversa desde aquí (null si se puede): texto de pantalla, no regla. */
    function porQueNoSeReversa(asiento) {
        if (!asiento || reversable(asiento)) return null;
        if (asiento.estado === 'reversado') {
            const por = asiento.reversado_por;
            return 'Este asiento ya está reversado' + (por ? ' por el asiento N.º ' + por.numero : '') + '.';
        }
        if (asiento.estado === 'reverso' || asiento.tipo === 'reverso') {
            return 'Es un reverso: no se reversa. Si el asiento original debía quedar, regístralo de nuevo.';
        }
        if (asiento.tipo === 'apertura') {
            return 'El asiento de apertura no se reversa desde el diario: se corrige desde la apertura contable.';
        }
        if (asiento.tipo === 'cierre') return 'El asiento de cierre no se reversa desde el diario: se deshace con su flujo.';
        const origen = asiento.origen;
        if (origen && origen.tipo === 'aplicacion_auxiliar') {
            return 'Este asiento es de un cobro o un pago de la cartera inicial: se anula desde la cartera inicial.';
        }
        if (origen) return 'Este asiento nace de su origen (' + textoDelOrigen(origen) + '): se anula desde allí.';
        return 'Este asiento no se reversa desde el diario.';
    }

    /* Lo que se envía al reversar: `motivo` tal como se escribió (lo valida el servidor) y `fecha` solo si se eligió (sin
       ella, la del asiento). La clave la pone el clavero. */
    function datosDelReverso(valores) {
        const datos = {motivo: String((valores && valores.motivo) || '')};
        const fecha = String((valores && valores.fecha) || '').trim();
        if (fecha) datos.fecha = fecha;
        return datos;
    }

    // Rechazos del reverso que son de la fecha elegida (400 del diario sin `errores`, o 409 del período): van al campo.
    const DE_LA_FECHA = ['fecha', 'fecha_del_reverso', 'fecha_futura', 'fecha_de_corte', 'anterior_al_corte', 'periodo_cerrado',
        'ejercicio_cerrado'];

    /* Los errores de campo que la pantalla pinta en el formulario del reverso con una respuesta rechazada (la de
       `FpContable`): los de `errores` (400 `validacion`: motivo, fecha) o, si es un rechazo de la fecha, su texto en
       `fecha`. null si no es de un campo (empresa cambiada, sesión, ya reversado…): eso va a la caja de mensajes. */
    function erroresDelReverso(respuesta) {
        if (!respuesta || respuesta.ok) return null;
        if (respuesta.errores && Object.keys(respuesta.errores).length) return respuesta.errores;
        if (DE_LA_FECHA.indexOf(respuesta.codigo) !== -1) return {fecha: [respuesta.texto]};
        return null;
    }

    function textoDelOrigen(origen) {
        if (!origen) return '';
        const partes = [ORIGENES[origen.tipo] || origen.tipo];
        if (origen.numero) partes.push('N.º ' + origen.numero);
        return partes.join(' · ');
    }

    /* `{codigo, consulta}` de la página del recorrido donde vive el origen, o null. */
    function enlaceDelOrigen(origen) {
        if (!origen || !PAGINA_DEL_ORIGEN[origen.tipo]) return null;
        return {codigo: PAGINA_DEL_ORIGEN[origen.tipo], consulta: {}};
    }

    function cuadra(totales) {
        return !!totales && totales.debe === totales.haber;
    }

    function tercero(linea) {
        const t = linea && linea.tercero;
        if (!t) return '';
        return [t.nombre, t.identificacion].filter(Boolean).join(' · ');
    }

    function documento(linea) {
        const d = linea && linea.documento;
        if (!d) return '';
        return (d.tipo === 'auxiliar_apertura' ? 'Documento de la cartera inicial' : 'Documento') + (d.numero ? ' ' + d.numero : '');
    }

    // ---------------------------------------------------------------- fechas y enlaces

    const ISO = /^(\d{4})-(\d{2})-(\d{2})$/;

    /* El mes de una fecha `AAAA-MM-DD`: `{desde, hasta}` (null si no es una fecha). */
    function mesDe(fecha) {
        const m = ISO.exec(String(fecha || ''));
        if (!m) return null;
        const ultimo = new Date(Date.UTC(Number(m[1]), Number(m[2]), 0)).getUTCDate();
        return {desde: m[1] + '-' + m[2] + '-01', hasta: m[1] + '-' + m[2] + '-' + String(ultimo).padStart(2, '0')};
    }

    /* Consulta de la página del mayor de una cuenta en un rango (la lee la pantalla del mayor, U5). */
    function consultaDelMayor(cuentaId, desde, hasta) {
        return {cuenta: cuentaId, desde: desde || null, hasta: hasta || null};
    }

    /* Consulta de la página del diario con el asiento inicial: el día del corte, solo la apertura. */
    function consultaDelAsientoInicial(corte) {
        return {tipo: 'apertura', desde: corte, hasta: corte};
    }

    // ---------------------------------------------------------------- la consulta del diario

    /* Los filtros que trae la URL de la página (`location.search`): solo los del diario (nunca `empresa`, que pone el
       cliente común), sin vacíos. Con URLSearchParams, que no lanza: un «%» suelto (un enlace roto o escrito a mano) queda
       como texto y, si llega a la API, vuelve como error de su campo; la página no se queda en «Cargando…». */
    function consultaDesde(busqueda) {
        const consulta = {};
        new URLSearchParams(String(busqueda || '')).forEach(function (valor, clave) {
            if (FILTROS.indexOf(clave) !== -1 && valor.trim()) consulta[clave] = valor.trim();
        });
        return consulta;
    }

    /* La consulta de GET diario/ con lo que tiene el formulario (`{desde, hasta, tipo, cuenta}`), lo que la URL trae
       además (origen) y la página. */
    function consultaDelDiario(valores, extra, pagina) {
        const consulta = {};
        ['desde', 'hasta', 'tipo', 'cuenta'].forEach(function (campo) {
            const valor = String((valores && valores[campo]) || '').trim();
            if (valor) consulta[campo] = valor;
        });
        ['origen_tipo', 'origen_id'].forEach(function (campo) {
            if (extra && extra[campo]) consulta[campo] = extra[campo];
        });
        if (pagina && Number(pagina) > 1) consulta.pagina = String(pagina);
        consulta.por_pagina = String(POR_PAGINA);
        return consulta;
    }

    // Los campos del formulario de filtros del diario.
    const CAMPOS_DEL_FORMULARIO = ['desde', 'hasta', 'tipo', 'cuenta'];

    /* Los filtros que aplicó la última consulta buena (la `consulta` enviada y el rango que respondió la API, que pone
       el mes en curso si no se eligió): `{desde, hasta, tipo, cuenta}`. La paginación repite estos, no lo que se haya
       escrito en el formulario sin pulsar «Ver asientos», y los devuelve al formulario. */
    function filtrosAplicados(consulta, datos) {
        const aplicados = {};
        CAMPOS_DEL_FORMULARIO.forEach(function (campo) {
            const valor = (campo === 'desde' || campo === 'hasta') && datos && datos[campo] ? datos[campo] : consulta && consulta[campo];
            aplicados[campo] = valor ? String(valor) : '';
        });
        return aplicados;
    }

    /* La consulta que queda en la URL de la página (sin `por_pagina`): así un enlace o «atrás» vuelve a lo mismo. */
    function busquedaDe(consulta) {
        const partes = FILTROS.filter(function (c) { return consulta[c]; }).map(function (c) {
            return encodeURIComponent(c) + '=' + encodeURIComponent(consulta[c]);
        });
        return partes.length ? '?' + partes.join('&') : '';
    }

    // Causas de provisionalidad que se resuelven en una página del recorrido (reportes.py): la pantalla enlaza allí.
    const CAUSA_EN_PAGINA = {inicio_sin_configurar: 'apertura', apertura_sin_confirmar: 'apertura',
        saldo_anterior_sin_confirmar: 'apertura', pendientes_de_confirmar: 'asientos',
        aplicaciones_sin_contabilizar: 'cartera'};

    /* Las causas de un reporte provisional (`causas_detalle` de GET diario/) con la página donde se resuelven, si la
       persona puede abrirla (`funciones` de la página; la apertura la abre cualquiera que vea el libro): `[{codigo, texto,
       pagina | null}]`. Provisional es un aviso, no un error. */
    function causas(datos, funciones) {
        const abreLa = {apertura: true, asientos: !!(funciones && funciones.asientos_manuales
            && funciones.asientos_manuales.acciones && funciones.asientos_manuales.acciones.ver),
        cartera: !!(funciones && funciones.cartera_inicial && funciones.cartera_inicial.acciones
            && funciones.cartera_inicial.acciones.ver)};
        return ((datos && datos.causas_detalle) || []).map(function (c) {
            const pagina = CAUSA_EN_PAGINA[c.codigo] || null;
            return {codigo: c.codigo, texto: c.texto, pagina: pagina && abreLa[pagina] ? pagina : null};
        });
    }

    /* La paginación de la respuesta, para los botones: `{pagina, paginas, anterior, siguiente, texto}`. Más allá de la
       última página (una URL vieja o escrita a mano), «anterior» lleva a la última, no a la página de al lado. */
    function paginas(paginacion) {
        const p = paginacion || {pagina: 1, paginas: 1, total: 0};
        return {pagina: p.pagina, paginas: p.paginas, anterior: p.pagina > 1 ? Math.min(p.pagina - 1, p.paginas) : null,
            siguiente: p.pagina < p.paginas ? p.pagina + 1 : null,
            texto: 'Página ' + p.pagina + ' de ' + p.paginas + ' · ' + plural(p.total || 0, 'asiento', 'asientos')};
    }

    // ---------------------------------------------------------------- el inicio: estado y próximos pasos

    function funcion(acceso, codigo) {
        return (acceso && acceso.funciones && acceso.funciones[codigo]) || null;
    }

    /* Quien entra puede abrir la página de esa función: está disponible y la ve, o le faltan datos (eso ya supone el
       permiso de verla, y la página dice qué falta). */
    function abre(acceso, codigo, accion) {
        const f = funcion(acceso, codigo);
        if (!f) return false;
        if (f.estado === 'datos_por_completar') return !accion || accion === 'ver';
        return f.estado === 'disponible' && !!f.acciones[accion || 'ver'];
    }

    function enlace(codigo, texto, consulta) {
        return {codigo: codigo, texto: texto, consulta: consulta || {}};
    }

    function fechaCorta(iso) {
        const m = ISO.exec(String(iso || ''));
        return m ? m[3] + '/' + m[2] + '/' + m[1] : '';
    }

    /* Los pasos del recorrido (la orden de la propietaria), con su estado según lo que la empresa tiene guardado:
       `[{codigo, titulo, texto, estado: hecho | siguiente | pendiente | no_disponible, enlaces: [{codigo, texto,
       consulta}]}]`. El primero que no está hecho ni bloqueado es el `siguiente`. Una etapa nunca se da por hecha por
       haber abierto una pantalla: sale de `etapas` de GET inicio/. */
    function pasos(datos) {
        const etapas = (datos && datos.etapas) || {};
        const acceso = (datos && datos.acceso) || {};
        const plan = etapas.plan_cuentas || {estado: 'no_disponible'};
        const apertura = etapas.apertura || {estado: 'no_disponible'};
        const corte = apertura.fecha ? fechaCorta(apertura.fecha) : '';
        const lista = [];

        function paso(codigo, titulo, estado, texto, enlaces) {
            lista.push({codigo: codigo, titulo: titulo, estado: estado, texto: texto,
                enlaces: (enlaces || []).filter(function (e) { return e; })});
        }

        // 1 · Plan de cuentas
        if (plan.estado === 'no_disponible') {
            paso('plan_cuentas', 'Plan de cuentas', 'no_disponible', plan.causa || '');
        } else if (plan.estado === 'sin_configurar') {
            paso('plan_cuentas', 'Plan de cuentas', null, 'Crea las cuentas una a una o importa el plan desde un archivo CSV o XLSX.', [
                abre(acceso, 'plan_cuentas') ? enlace('cuentas', abre(acceso, 'plan_cuentas', 'crear')
                    ? 'Crear el plan de cuentas' : 'Ver el plan de cuentas') : null,
                abre(acceso, 'importar_cuentas', 'importar') ? enlace('cuentas_importar', 'Importar el plan de cuentas') : null]);
        } else {
            paso('plan_cuentas', 'Plan de cuentas', 'hecho', plural(plan.cuentas || 0, 'cuenta', 'cuentas')
                + (plan.estado === 'importado' && plan.importado_en ? ', importado el ' + fechaCorta(plan.importado_en) : '') + '.',
            [abre(acceso, 'plan_cuentas') ? enlace('cuentas', 'Revisar el plan de cuentas') : null]);
        }

        // A la apertura: con el texto de lo que se hace si el rol puede hacerlo (`accion`), y si no, para verla.
        const irApertura = function (texto, accion) {
            if (!abre(acceso, 'apertura')) return null;
            return enlace('apertura', !accion || abre(acceso, 'apertura', accion) ? texto : 'Ver la apertura');
        };
        const etapa = apertura.estado;
        const orden = {sin_configurar: 0, pendiente: 1, en_revision: 2, confirmada: 3};
        if (etapa === 'no_disponible') {
            paso('inicio', 'Cómo empezar y fecha de corte', 'no_disponible', apertura.causa || '');
            paso('saldos', 'Saldos al corte y auxiliares', 'no_disponible', apertura.causa || '');
            paso('confirmar', 'Revisar y confirmar la apertura', 'no_disponible', apertura.causa || '');
        } else {
            const n = orden[etapa] === undefined ? 0 : orden[etapa];
            // 2 · Cómo empezar
            paso('inicio', 'Cómo empezar y fecha de corte', n >= 1 ? 'hecho' : null,
                n >= 1 ? 'Fecha de corte: ' + corte + '.'
                    : 'Elige cómo empieza la contabilidad: con los saldos al corte respaldados por los estados financieros, '
                    + 'o con la reconstrucción histórica de los años anteriores. Después, la fecha de corte.',
                [n >= 1 ? irApertura('Ver la apertura') : irApertura('Elegir cómo empezar', 'preparar')]);
            // 3 · Saldos, errores por fila y auxiliares. Hecho no dice «saldos cargados»: una empresa que empieza sin saldos
            // (inicio de actividades) también llega aquí, y GET inicio/ no dice si la apertura lleva saldos.
            paso('saldos', 'Saldos al corte y auxiliares', n >= 2 ? 'hecho' : null,
                n >= 3 ? 'Apertura revisada.' : n === 2 ? 'Apertura enviada a revisión.'
                    : 'Carga los saldos al corte (a mano o desde un archivo), corrige los errores de cada fila y completa los '
                    + 'auxiliares: clientes, proveedores, inventario, bancos.',
                [n === 1 ? irApertura('Continuar la apertura', 'preparar') : null]);
            // 4 · Revisar y confirmar
            paso('confirmar', 'Revisar y confirmar la apertura', n >= 3 ? 'hecho' : null,
                n >= 3 ? 'Apertura confirmada al ' + corte + '.'
                    : 'Quien revisa comprueba los saldos y su respaldo y confirma la apertura: queda su nombre y la hora.',
                [n === 2 ? irApertura('Revisar y confirmar', 'confirmar') : null]);
        }

        // 5 · Asiento inicial, diario, mayor y balance. Confirmada no basta para decir que hubo asiento inicial: la apertura
        // sin saldos (inicio de actividades) se confirma sin él, y GET inicio/ no trae ni `sin_saldos` ni el asiento
        // (interfaz-pendiente/U3.md §1). Se dice lo que se sabe y se enlaza al diario del corte, solo la apertura.
        const verLibro = abre(acceso, 'diario_mayor');
        const libro = funcion(acceso, 'diario_mayor');
        if (!verLibro && libro && libro.estado !== 'datos_por_completar') {
            paso('libro', 'Asiento inicial, diario, mayor y balance', 'no_disponible', libro.texto || '');
        } else if (etapa === 'confirmada') {
            paso('libro', 'Asiento inicial, diario, mayor y balance', 'hecho',
                'Apertura confirmada al ' + corte + ': si la empresa empezó con saldos, su asiento inicial está en el diario '
                + 'de esa fecha.', [
                    enlace('diario', 'Diario del corte', consultaDelAsientoInicial(apertura.fecha)),
                    enlace('diario', 'Libro diario'), enlace('mayor', 'Libro mayor'),
                    enlace('balance', 'Balance de comprobación al corte', {desde: apertura.fecha, hasta: apertura.fecha}),
                    enlace('balance', 'Balance de comprobación del mes')]);
        } else {
            paso('libro', 'Asiento inicial, diario, mayor y balance', null,
                'Al confirmar la apertura se registra el asiento inicial; desde ahí, el diario, el mayor y el balance.',
                [verLibro ? enlace('diario', 'Libro diario') : null]);
        }

        // 6 · Operación posterior: cobro de la cartera inicial y asiento manual
        const cartera = funcion(acceso, 'cartera_inicial');
        const manuales = funcion(acceso, 'asientos_manuales');
        const enConstruccion = [cartera, manuales].filter(function (f) { return f && f.estado === 'modulo_pendiente'; })
            .map(function (f) { return f.texto; });
        const enlaces = [
            abre(acceso, 'cartera_inicial') ? enlace('cartera', abre(acceso, 'cartera_inicial', 'cobrar')
                ? 'Cobrar o pagar la cartera inicial' : 'Ver la cartera inicial') : null,
            abre(acceso, 'asientos_manuales', 'registrar') ? enlace('asiento_nuevo', 'Registrar un asiento manual') : null,
            abre(acceso, 'asientos_manuales') ? enlace('asientos', 'Asientos manuales y borradores') : null];
        let texto = 'Cobra o paga la cartera inicial y registra asientos manuales: los saldos del mayor y del balance se '
            + 'actualizan con cada asiento.';
        if (enConstruccion.length) texto += ' ' + enConstruccion.join(' ');
        paso('operacion', 'Operación posterior', etapa === 'confirmada' && enlaces.some(Boolean) ? null : 'pendiente', texto,
            etapa === 'confirmada' ? enlaces : []);

        // El primero sin estado que pueda hacerse es el siguiente; los demás sin estado, pendientes.
        let siguiente = false;
        lista.forEach(function (p) {
            if (p.estado) return;
            if (!siguiente && p.enlaces.length) {
                p.estado = 'siguiente';
                siguiente = true;
            } else {
                p.estado = 'pendiente';
            }
        });
        return lista;
    }

    const ESTADOS_DEL_PASO = {hecho: 'Hecho', siguiente: 'Siguiente paso', pendiente: 'Pendiente',
        no_disponible: 'No disponible'};

    /* El texto corto de una etapa de GET inicio/ para el resumen de arriba. */
    function textoDeLaEtapa(codigo, etapa) {
        const e = etapa || {};
        if (e.estado === 'no_disponible') return 'No disponible';
        if (codigo === 'plan_cuentas') {
            return {sin_configurar: 'Sin configurar', configurado: 'Configurado', importado: 'Importado'}[e.estado] || e.estado;
        }
        if (codigo === 'apertura') {
            return {sin_configurar: 'Sin configurar', pendiente: 'En preparación', en_revision: 'En revisión',
                confirmada: 'Confirmada'}[e.estado] || e.estado;
        }
        return e.estado || '';
    }

    /* Avisos y datos por completar de las funciones del recorrido que la persona puede usar, sin repetir: `[{codigo,
       texto, url, cantidad}]`. Lo de las funciones que no ve, no se dice. */
    function avisos(acceso) {
        const vistos = {}, lista = [];
        ['plan_cuentas', 'apertura', 'cartera_inicial', 'historico', 'asientos_manuales', 'diario_mayor'].forEach(function (c) {
            const f = funcion(acceso, c);
            if (!f) return;
            (f.faltan || []).concat(f.avisos || []).forEach(function (a) {
                if (vistos[a.codigo]) return;
                vistos[a.codigo] = true;
                lista.push({codigo: a.codigo, texto: a.texto, url: a.url || null,
                    cantidad: a.cantidad === undefined ? null : a.cantidad});
            });
        });
        return lista;
    }

    const ORIGENES_DE_PENDIENTES = {revision: 'Revisión del mes', capturas: 'Recibos por completar',
        importacion: 'Documentos importados pendientes de revisión'};

    /* Los orígenes consultados que no tienen nada pendiente (los demás salen en `pendientes`). */
    function origenesSinPendientes(datos) {
        const con = {};
        ((datos && datos.pendientes) || []).forEach(function (p) { con[p.origen] = true; });
        return ((datos && datos.origenes) || []).filter(function (o) { return !con[o]; })
            .map(function (o) { return ORIGENES_DE_PENDIENTES[o] || o; });
    }

    function textoDeComprobacion(c) {
        return COMPROBACIONES[c.codigo] || c.codigo;
    }

    /* Una entrada de `detalle` de una comprobación de integridad, como texto (con su asiento, si lo cita). */
    function detalleDeComprobacion(entrada) {
        if (!entrada || typeof entrada !== 'object') return String(entrada);
        return Object.keys(entrada).filter(function (k) { return k !== 'asiento'; }).map(function (k) {
            const v = entrada[k];
            return k.replace(/_/g, ' ') + ': ' + (v !== null && typeof v === 'object' ? JSON.stringify(v) : String(v));
        }).join(' · ');
    }

    return {
        RUTAS: RUTAS, TIPOS: TIPOS, ESTADOS: ESTADOS, REVERSABLES: REVERSABLES, POR_PAGINA: POR_PAGINA, FILTROS: FILTROS,
        COMPROBACIONES: COMPROBACIONES, ESTADOS_DEL_PASO: ESTADOS_DEL_PASO,
        ruta: ruta, plural: plural, tipoDe: tipoDe, estadoDe: estadoDe,
        reversable: reversable, puedeReversar: puedeReversar, accionesDeLaFicha: accionesDeLaFicha,
        porQueNoSeReversa: porQueNoSeReversa,
        datosDelReverso: datosDelReverso, erroresDelReverso: erroresDelReverso,
        textoDelOrigen: textoDelOrigen, enlaceDelOrigen: enlaceDelOrigen,
        cuadra: cuadra, tercero: tercero, documento: documento,
        mesDe: mesDe, consultaDelMayor: consultaDelMayor, consultaDelAsientoInicial: consultaDelAsientoInicial,
        consultaDesde: consultaDesde, consultaDelDiario: consultaDelDiario, filtrosAplicados: filtrosAplicados,
        busquedaDe: busquedaDe, paginas: paginas,
        causas: causas,
        abre: abre, pasos: pasos, textoDeLaEtapa: textoDeLaEtapa, avisos: avisos, origenesSinPendientes: origenesSinPendientes,
        textoDeComprobacion: textoDeComprobacion, detalleDeComprobacion: detalleDeComprobacion
    };
}));
