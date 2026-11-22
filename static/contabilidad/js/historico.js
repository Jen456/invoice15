/* «Documentos anteriores al corte» y cobertura por mes (recorrido contable, paquete U6). Pantalla funcional: el diseño lo
   hace Codex después.
   API que consume (bajo /contabilidad/api/):
   - GET, POST apertura/cobertura/ (P3): lo declarado de cada mes y ámbito desde el primer mes de la contabilidad, sus
     hechos y lo que hoy contradice darlo por conciliado; declarar pendiente, parcial o conciliada (`add_apertura`;
     conciliada, y cambiar un mes ya conciliado, además `change_confirmacion_apertura`: sin él, ese mes es de solo
     lectura). Sin clave: la versión del mes hace de guarda.
   - POST apertura/guarda-importacion/ (P7): encender o apagar la guarda de la importación con su motivo
     (`change_confirmacion_apertura`; la versión es la de la configuración del inicio contable).
   - GET apertura/historico/ · POST apertura/historico/<doc>/destino/ · POST apertura/historico/vinculos/<id>/anular/
     (P11): los documentos importados anteriores al corte, su destino y anular un vínculo. Plan Ilimitado o
     Multiempresa: sin él la función llega `sin_licencia` y la API responde 403 `licencia`, que aquí es un estado de la
     pantalla, no un error. Mientras P11 no esté unido, la función llega `modulo_pendiente` y la lista no se pide.
   Todo lo común sale de window.FpContable (static/contabilidad/js/api.js): empresa en la consulta y en el cuerpo, CSRF,
   respuestas que no son JSON (413, sesión caducada, CSRF), 409, errores por campo, claves de envío y formato de importes
   y fechas. Aquí no se llama a fetch ni se vuelve a escribir nada de eso.

   La lógica sin DOM (rutas, qué se envía, qué se pinta en cada celda, qué contradice conciliar, qué destinos admite un
   documento) va en la fábrica de abajo; con Node (tests/frontend/historico.test.cjs y tests/test_pagina_historico.py) el
   archivo exporta esa lógica y no pinta nada. Los nombres de ámbitos, estados, fuentes y hechos y los textos de lo que
   contradice conciliar son los del servidor (cobertura.TEXTOS_PERIODO, P3): los vigila tests/test_pagina_historico.py.

   La URL guarda `?anio=` (la cobertura), `?estado=` y `?pagina=` (los documentos). */
(function (fabrica) {
    'use strict';
    const H = fabrica();
    if (typeof module === 'object' && module && module.exports) {
        module.exports = H;
        return;
    }
    const fp = window.FpContable;
    const raiz = document.getElementById('fpHistorico');
    if (!fp || !raiz) return;
    H.pantalla(fp, raiz, window);
}(function () {
    'use strict';

    // ---------------------------------------------------------------- rutas, nombres y textos del servidor

    const RUTAS = {
        cobertura: 'apertura/cobertura/',
        guarda: 'apertura/guarda-importacion/',
        historico: 'apertura/historico/',
        destino: 'apertura/historico/{id}/destino/',
        anular: 'apertura/historico/vinculos/{id}/anular/'
    };
    // Los ámbitos de cada mes (modelos_apertura.AMBITOS), en su orden.
    const AMBITOS = [['contabilidad', 'Contabilidad'], ['documentos', 'Documentos'], ['cartera', 'Cartera'],
        ['inventario', 'Inventario'], ['bancos', 'Bancos']];
    // Los de la cobertura de la apertura (cobertura.ambitos_de), en su orden.
    const AMBITOS_DE_LA_APERTURA = [['contabilidad', 'Contabilidad'], ['cartera', 'Cartera (clientes y proveedores)'],
        ['inventario', 'Inventario'], ['bancos', 'Bancos'], ['activos', 'Activos fijos'], ['tributario', 'Saldos tributarios']];
    const ESTADOS = {sin_cobertura: 'Sin cobertura', pendiente: 'Pendiente', parcial: 'Parcial', conciliada: 'Conciliada',
        no_aplica: 'No aplica'};
    const DECLARABLES = ['pendiente', 'parcial', 'conciliada'];   // cobertura.ESTADOS_DECLARABLES
    const FUENTES = [['aplicacion', 'La aplicación'], ['asientos_importados', 'Asientos importados'],
        ['asientos_manuales', 'Asientos manuales'], ['documentos_importados', 'Documentos importados'], ['otra', 'Otra']];
    const DE_ASIENTOS = ['asientos_importados', 'asientos_manuales'];   // cobertura.DE_ASIENTOS
    // Los hechos de cada mes (cobertura.HECHOS_ORDEN). null = desconocido: «sin dato», nunca cero.
    const HECHOS = [['asientos', 'Asientos en el libro'],
        ['aplicaciones_sin_contabilizar', 'Cobros, pagos o descargos sobre saldos iniciales sin contabilizar'],
        ['documentos_reconstruccion', 'Documentos destinados a la reconstrucción'],
        ['asientos_importados', 'Asientos importados'], ['lotes_sin_terminar', 'Lotes de importación sin terminar'],
        ['con_error', 'Filas importadas con error'], ['excepciones_pendientes', 'Expedientes con una excepción sin resolver']];
    // Lo que contradice declarar un mes conciliado: los textos de cobertura.TEXTOS_PERIODO (P3) y el de la causa
    // `motor_pendiente` del registro de provisionalidad (reportes.CAUSAS). `{n}` = el hecho del mismo nombre.
    const CONTRADICEN = {
        aplicaciones_sin_contabilizar: 'Hay {n} cobro(s), pago(s) o descargo(s) sobre saldos iniciales del mes sin contabilizar.',
        excepciones_pendientes: 'Hay {n} expediente(s) del mes con una excepción sin resolver.',
        lotes_sin_terminar: 'Hay {n} lote(s) de importación del mes sin terminar.',
        con_error: 'Hay {n} fila(s) importadas del mes con error.',
        asientos: 'La fuente declarada son asientos y el mes no tiene ninguno en el libro.',
        motor_pendiente: 'Los documentos de la operación todavía no se contabilizan.'
    };
    // Destinos de un documento anterior al corte (modelos_apertura.DESTINOS).
    const DESTINOS = [['consulta', 'Consulta'], ['auxiliar_apertura', 'Auxiliar de la apertura'],
        ['reconstruccion', 'Reconstrucción']];
    const FILTROS = ['pendiente', 'destinado', 'todos'];
    const COMPROBANTES = {'01': 'Factura', '03': 'Liquidación de compra', '04': 'Nota de crédito', '05': 'Nota de débito',
        '06': 'Guía de remisión', '07': 'Comprobante de retención'};
    const CLASIFICACIONES = {pendiente: 'Sin clasificar', emitido: 'Emitido por la empresa (venta)',
        recibido: 'Recibido por la empresa (compra o gasto)', ajeno: 'Documento ajeno a la empresa',
        revision_manual: 'Requiere revisión manual'};
    const COINCIDENCIAS = {clave_acceso: 'Por clave de acceso', revisada: 'Revisada'};
    // Los permisos que un 403 `sin_permiso` puede decir que faltan (`permisos`), con el nombre que entiende quien lo lee.
    const PERMISOS = {view_apertura: 'ver la apertura contable', add_apertura: 'preparar la apertura contable',
        change_confirmacion_apertura: 'confirmar la apertura contable', view_documentoimportado: 'ver los documentos importados'};
    const URL_SUSCRIPCION = '/suscripcion/';   // core/suscripciones/reglas.URL_SUSCRIPCION
    const URL_DOCUMENTO = '/importacion/documentos/{id}/';   // la ficha del documento en la importación

    const TEXTOS = {
        sin_inicio: 'Todavía no hay inicio contable: elige cómo empieza la contabilidad y su fecha de corte en la apertura. '
            + 'Sin corte no hay documentos anteriores al corte ni meses que declarar.',
        ir_a_la_apertura: 'Ir a la apertura contable',
        guarda_encendida: 'Encendida: un comprobante recibido emitido hasta el corte ({corte}, inclusive) se marca «Incluido en '
            + 'la apertura» y pide confirmación para crear la compra o registrar la retención; uno que respalda la apertura '
            + 'no se incorpora.',
        guarda_apagada: 'Apagada: la importación no mira el corte y un comprobante recibido emitido hasta el corte '
            + '({corte}) se puede incorporar como compra sin aviso. Enciéndela para que lo marque como incluido en la '
            + 'apertura, pida confirmación y bloquee los que respaldan la apertura.',
        guarda_sin_cambio: 'La guarda ya estaba {estado}: no se cambió nada.',
        guarda_cambiada: 'Guarda de la importación {estado}.',
        conciliada_solo_lectura: 'Este mes está conciliado: solo lo cambia quien puede confirmar la apertura.',
        solo_lectura: 'Solo lectura: la cobertura de los meses la declara quien prepara la apertura.',
        contradicen: 'Hoy impide declararla conciliada:',
        no_conciliable: 'Hoy no se puede conciliar',
        contradice_otro: 'Lo registrado en el mes lo impide ({codigo}).',
        sin_meses: 'Este año no tiene meses que declarar: la contabilidad empieza el {desde} y solo se declaran los meses '
            + 'desde ese, hasta el mes en curso.',
        sin_cobertura_todos: 'Ningún mes del año tiene una declaración: todos están sin cobertura.',
        sin_cobertura: '{n} mes(es) sin ninguna declaración: {meses}.',
        declarada: 'Cobertura de {ambito} en {mes} guardada: {estado}.',
        version: 'Otra persona cambió la cobertura de este mes mientras la editabas: la tabla y los datos de arriba ya muestran '
            + 'cómo quedó. Lo que escribiste sigue en el formulario: revísalo y vuelve a guardar si todavía corresponde.',
        causa: 'Causa {n}: ',
        sin_documentos: {pendiente: 'No hay documentos importados anteriores al corte sin destino.',
            destinado: 'Ningún documento anterior al corte tiene destino todavía.',
            todos: 'No hay documentos importados anteriores al corte.'},
        documentos: '{n} documento(s) · página {pagina} de {paginas}',
        resumen: '{pendientes} sin destino · {destinados} con destino',
        sin_destino: 'Sin destino',
        destinado: 'Destino de {documento} guardado: {destino}.',
        repetido: 'Ese destino ya estaba guardado (el mismo envío): no se repitió nada.',
        revision_aprobada: 'El documento quedó aprobado en la importación; su propuesta de la importación no se contabiliza.',
        anulado: 'Vínculo de {documento} anulado: el documento vuelve a quedar sin destino.',
        ambiguo: 'Hay varios auxiliares posibles: elige uno y confirma la coincidencia.',
        no_coincide: 'Estos datos del documento no coinciden con los del auxiliar:',
        ver_planes: 'Ver los planes',
        falta_permiso: 'Falta el permiso de {permiso}.',
        licencia: 'Los documentos importados son de los planes Ilimitado y Multiempresa.'
    };

    function ruta(nombre, id) {
        const plantilla = RUTAS[nombre];
        if (!plantilla) throw new Error('Ruta desconocida: ' + nombre);
        if (plantilla.indexOf('{id}') === -1) return plantilla;
        if (id === undefined || id === null || id === '') throw new Error('La ruta ' + nombre + ' necesita un id.');
        return plantilla.replace('{id}', encodeURIComponent(String(id)));
    }

    function nombreDe(lista, codigo) {
        const par = lista.filter(function (p) { return p[0] === codigo; })[0];
        return par ? par[1] : (codigo || '');
    }

    function nombreDelEstado(estado) {
        return ESTADOS[estado] || estado || ESTADOS.sin_cobertura;
    }

    function nombreDelAmbito(ambito) {
        return nombreDe(AMBITOS, ambito);
    }

    function nombreDeLaFuente(fuenteTipo) {
        return fuenteTipo ? nombreDe(FUENTES, fuenteTipo) : '';
    }

    function poner(texto, datos) {
        return String(texto).replace(/\{(\w+)\}/g, function (todo, clave) {
            return datos && datos[clave] !== undefined && datos[clave] !== null ? String(datos[clave]) : todo;
        });
    }

    // ---------------------------------------------------------------- inicio contable y guarda

    /* Lo que se dice del inicio contable: `[[término, valor]]`. Sin configuración, vacío. */
    function resumenDelInicio(c, formato) {
        if (!c) return [];
        const f = formato.fecha;
        const filas = [];
        if (c.modalidad === 'historial') {
            filas.push(['Cómo empieza', 'Reconstrucción histórica']);
            filas.push(['Historial', 'Del ' + f(c.historial_desde) + ' al ' + f(c.historial_hasta)]);
            filas.push(['Saldo anterior al historial', 'La apertura al ' + f(c.fecha_corte)]);
            filas.push(['La operación empieza', f(c.operaciones_desde)]);
        } else {
            filas.push(['Cómo empieza', 'Saldos al corte (estados financieros)']);
            filas.push(['Fecha de corte', f(c.fecha_corte)]);
            filas.push(['La contabilidad empieza', f(c.contabilidad_desde)]);
        }
        filas.push(['Documentos anteriores al corte', 'Los emitidos hasta el ' + f(c.fecha_corte) + ', inclusive']);
        filas.push(['Guarda de la importación', c.guarda_importacion ? 'Encendida' : 'Apagada']);
        return filas;
    }

    function textoDeLaGuarda(c, formato) {
        if (!c) return '';
        return poner(c.guarda_importacion ? TEXTOS.guarda_encendida : TEXTOS.guarda_apagada,
            {corte: formato.fecha(c.fecha_corte)});
    }

    /* El formulario de la guarda solo si el rol confirma la apertura (y el plan deja guardar) y hay inicio contable. */
    function puedeCambiarLaGuarda(funciones, configuracion) {
        const acciones = ((funciones || {}).apertura || {}).acciones || {};
        return !!(configuracion && acciones.confirmar);
    }

    /* `{version, activa, motivo}`: la versión es la de la configuración que se leyó (la guarda la sube). */
    function datosDeLaGuarda(configuracion, valores) {
        return {version: configuracion ? configuracion.version : null, activa: !!valores.activa,
            motivo: valores.motivo === undefined || valores.motivo === null ? '' : String(valores.motivo)};
    }

    function textoDelCambioDeLaGuarda(datos) {
        const c = (datos || {}).configuracion || {};
        const estado = c.guarda_importacion ? 'encendida' : 'apagada';
        return poner(datos && datos.cambiada ? TEXTOS.guarda_cambiada : TEXTOS.guarda_sin_cambio, {estado: estado});
    }

    // ---------------------------------------------------------------- cobertura por ámbito de la apertura

    /* La cobertura por ámbito (`ambitos` de GET cobertura/), en su orden: `[{codigo, nombre, estado, etiqueta, causas}]`. */
    function ambitosDeLaApertura(ambitos) {
        if (!ambitos) return [];
        return AMBITOS_DE_LA_APERTURA.filter(function (p) { return ambitos[p[0]]; }).map(function (p) {
            const a = ambitos[p[0]];
            return {codigo: p[0], nombre: p[1], estado: a.estado, etiqueta: nombreDelEstado(a.estado),
                causas: Array.isArray(a.causas) ? a.causas.map(String) : []};
        });
    }

    // ---------------------------------------------------------------- cobertura por mes

    function textoDeContradiccion(codigo, hechos) {
        const plantilla = CONTRADICEN[codigo];
        if (!plantilla) return poner(TEXTOS.contradice_otro, {codigo: codigo});
        return poner(plantilla, {n: hechos ? hechos[codigo] : null});
    }

    /* Lo que contradiría declarar el ámbito conciliado con la fuente `fuenteTipo` (la elegida en el formulario): lo que
       trae el servidor (`contradicen`, calculado con la fuente declarada), con «ningún asiento» calculado otra vez para
       esa fuente, en el orden del servidor (los hechos, después «ningún asiento», después las causas del registro).
       `[{codigo, texto}]`. */
    function contradiccionesPara(declaracion, fuenteTipo) {
        const d = declaracion || {};
        const hechos = d.hechos || {};
        const codigos = (d.contradicen || []).filter(function (c) { return c !== 'asientos'; });
        const deHechos = codigos.filter(function (c) { return c !== 'motor_pendiente' && CONTRADICEN[c]; });
        const resto = codigos.filter(function (c) { return deHechos.indexOf(c) === -1; });
        const ningunAsiento = DE_ASIENTOS.indexOf(fuenteTipo) !== -1 && hechos.asientos === 0 ? ['asientos'] : [];
        return deHechos.concat(ningunAsiento, resto).map(function (codigo) {
            return {codigo: codigo, texto: textoDeContradiccion(codigo, hechos)};
        });
    }

    /* Qué pinta la celda de un ámbito en un mes. `editable`: el rol declara y, si ya está conciliada, también concilia. */
    function celda(declaracion, capacidades) {
        const d = declaracion || {};
        const cap = capacidades || {};
        const estado = d.estado || 'sin_cobertura';
        const editable = !!cap.declarar && (estado !== 'conciliada' || !!cap.conciliar);
        return {estado: estado, etiqueta: nombreDelEstado(estado), fuente: nombreDeLaFuente(d.fuente_tipo),
            contradicen: (d.contradicen || []).length, editable: editable,
            accion: editable ? (estado === 'sin_cobertura' ? 'Declarar' : 'Cambiar') : 'Ver'};
    }

    /* Los meses del año para la tabla: `[{mes, nombre, celdas: [{ambito, nombre, …celda}]}]`. */
    function filasDeMeses(periodos, capacidades, formato) {
        return (periodos || []).map(function (p) {
            return {mes: p.mes, nombre: formato.mes(p.mes), celdas: AMBITOS.map(function (a) {
                return Object.assign({ambito: a[0], nombre: a[1]}, celda((p.ambitos || {})[a[0]], capacidades));
            })};
        });
    }

    /* Los estados que el formulario ofrece: pendiente y parcial a quien declara; conciliada, solo a quien concilia. */
    function opcionesDeEstado(capacidades) {
        const cap = capacidades || {};
        return DECLARABLES.filter(function (e) { return e !== 'conciliada' || !!cap.conciliar; });
    }

    function hechosDelMes(hechos) {
        const h = hechos || {};
        return HECHOS.map(function (p) {
            const valor = h[p[0]];
            return {codigo: p[0], nombre: p[1], valor: valor === null || valor === undefined ? 'sin dato' : String(valor)};
        });
    }

    /* El detalle de un ámbito en un mes, para el panel: título, lo declarado, los hechos, lo que contradice conciliarlo,
       si es de solo lectura (y por qué) y los valores con que abre el formulario. */
    function detalleDelMes(declaracion, ambito, mes, capacidades, formato) {
        const d = declaracion || {};
        const c = celda(d, capacidades);
        const datos = [['Estado', c.etiqueta]];
        if (d.fuente_tipo) datos.push(['Fuente', c.fuente + (d.fuente ? ' · ' + d.fuente : '')]);
        if (d.causas && d.causas.length) datos.push(['Causas', d.causas.join(' · ')]);
        if (d.declarado_por || d.declarado_en) {
            datos.push(['Declarado', [d.declarado_por, formato.fechaHora(d.declarado_en)].filter(Boolean).join(' · ')]);
        }
        let lectura = null;
        if (!c.editable) lectura = (capacidades || {}).declarar ? TEXTOS.conciliada_solo_lectura : TEXTOS.solo_lectura;
        const estado = DECLARABLES.indexOf(d.estado) !== -1 ? d.estado : 'pendiente';
        return {
            titulo: nombreDelAmbito(ambito) + ' · ' + formato.mes(mes), datos: datos, hechos: hechosDelMes(d.hechos),
            contradicen: contradiccionesPara(d, d.fuente_tipo), editable: c.editable, lectura: lectura,
            opciones: opcionesDeEstado(capacidades),
            valores: {mes: mes, ambito: ambito, version: d.version === null || d.version === undefined ? 0 : d.version,
                estado: estado, fuente_tipo: d.fuente_tipo || '', fuente: d.fuente || '',
                causas: (d.causas || []).join('\n')}
        };
    }

    function lineas(texto) {
        return String(texto === null || texto === undefined ? '' : texto).split(/\r?\n/).map(function (l) {
            return l.trim();
        }).filter(Boolean);
    }

    /* El cuerpo de POST cobertura/ con lo escrito: `{version, mes, ambito, estado, fuente_tipo, fuente, causas}` (las
       causas, una por línea, sin las vacías). */
    function datosDeLaDeclaracion(v) {
        const version = v.version === '' || v.version === null || v.version === undefined ? 0 : Number(v.version);
        return {version: isNaN(version) ? v.version : version, mes: v.mes, ambito: v.ambito, estado: v.estado,
            fuente_tipo: v.fuente_tipo, fuente: v.fuente === undefined || v.fuente === null ? '' : String(v.fuente),
            causas: lineas(v.causas)};
    }

    /* Los errores de la API en los campos del formulario: los de una causa (`causas.3`) van al campo de las causas, con
       su número. */
    function erroresDelFormulario(errores) {
        const salida = {};
        Object.keys(errores || {}).forEach(function (campo) {
            const textos = [].concat(errores[campo]).map(String);
            const m = /^causas\.(\d+)$/.exec(campo);
            const destino = m ? 'causas' : campo;
            const prefijo = m ? poner(TEXTOS.causa, {n: Number(m[1]) + 1}) : '';
            salida[destino] = (salida[destino] || []).concat(textos.map(function (t) { return prefijo + t; }));
        });
        return salida;
    }

    /* Lo que la pantalla hace con un rechazo de POST cobertura/: `{errores, texto, detalle, periodo}`. `errores` va a los
       campos (400); `detalle`, la lista de lo que contradice conciliar (409 `periodo_con_pendientes`); `periodo`, el mes
       como quedó (409 `version`); null si es de los que pinta la caja de mensajes común (sesión, empresa, red…). */
    function rechazoDeLaDeclaracion(r) {
        if (r.tipo === 'validacion') return {errores: erroresDelFormulario(r.errores), texto: r.texto, detalle: [], periodo: null};
        if (r.tipo === 'conflicto' && r.codigo === 'periodo_con_pendientes') {
            const detalle = ((r.datos || {}).causas_detalle || []).map(function (c) { return c.texto; });
            return {errores: {}, texto: r.texto, detalle: detalle, periodo: null};
        }
        if (r.tipo === 'version') return {errores: {}, texto: TEXTOS.version, detalle: [], periodo: (r.datos || {}).periodo || null};
        if (r.tipo === 'permiso' || r.tipo === 'licencia' || r.tipo === 'datos' || r.tipo === 'conflicto') {
            return {errores: {}, texto: r.texto, detalle: [], periodo: null};
        }
        return null;
    }

    /* Reemplaza un mes en la respuesta de GET cobertura/ (con `sin_cobertura` al día). Devuelve la cobertura nueva. */
    function conMes(cobertura, periodo) {
        if (!cobertura || !periodo) return cobertura;
        const periodos = (cobertura.periodos || []).map(function (p) { return p.mes === periodo.mes ? periodo : p; });
        const sin = periodos.filter(function (p) {
            return AMBITOS.every(function (a) { return ((p.ambitos || {})[a[0]] || {}).estado === 'sin_cobertura'; });
        }).map(function (p) { return p.mes; });
        return Object.assign({}, cobertura, {periodos: periodos, sin_cobertura: sin});
    }

    function textoSinCobertura(cobertura, formato) {
        const sin = (cobertura || {}).sin_cobertura || [];
        const periodos = (cobertura || {}).periodos || [];
        if (!sin.length) return '';
        if (sin.length === periodos.length) return TEXTOS.sin_cobertura_todos;
        return poner(TEXTOS.sin_cobertura, {n: sin.length, meses: sin.map(formato.mes).join(', ')});
    }

    /* Años que se pueden pedir: desde el de `contabilidad_desde` hasta el en curso (el que responde GET sin `anio`). */
    function anios(configuracion, anioActual) {
        if (!configuracion || !anioActual) return anioActual ? [anioActual] : [];
        const desde = Number(String(configuracion.contabilidad_desde).slice(0, 4));
        const salida = [];
        for (let a = Math.min(desde, anioActual); a <= anioActual; a++) salida.push(a);
        return salida;
    }

    // ---------------------------------------------------------------- documentos anteriores al corte (P11)

    /* Si la lista de documentos se pide y qué se dice en su lugar: `{estado, leer, destinar, texto, faltan, planes}`. Sin
       la función disponible (P11 sin unir, sin plan Ilimitado o Multiempresa, sin permiso, con datos por completar) no
       se pide nada: se dice por qué. */
    function estadoDeDocumentos(funciones, licencia) {
        const f = (funciones || {}).historico || {};
        const estado = f.estado || 'modulo_pendiente';
        const acciones = f.acciones || {};
        if (estado === 'disponible') {
            return {estado: estado, leer: !!acciones.ver, destinar: !!acciones.destinar, texto: null, faltan: [], planes: null};
        }
        return {estado: estado, leer: false, destinar: false, texto: f.texto || '', faltan: f.faltan || [],
            planes: estado === 'sin_licencia' && licencia && licencia.puede_gestionar ? URL_SUSCRIPCION : null};
    }

    /* Una respuesta de la lista que no fue un éxito, como estado de la sección (licencia, permiso, datos por completar)
       o null si es de los que pinta la caja de mensajes común. */
    function estadoDelRechazo(r, licencia) {
        if (r.tipo === 'licencia') {
            return {estado: 'sin_licencia', leer: false, destinar: false, texto: r.texto, faltan: [],
                planes: licencia && licencia.puede_gestionar ? URL_SUSCRIPCION : null};
        }
        if (r.tipo === 'permiso') {
            // P11 pide todos sus permisos a la vez y dice cuáles faltan (p. ej. ver los documentos importados).
            const faltan = ((r.datos || {}).permisos || []).map(function (codigo) {
                return {codigo: codigo, texto: poner(TEXTOS.falta_permiso, {permiso: PERMISOS[codigo] || codigo}), url: null};
            });
            return {estado: 'sin_permiso', leer: false, destinar: false, texto: r.texto, faltan: faltan, planes: null};
        }
        if (r.tipo === 'datos') {
            return {estado: 'datos_por_completar', leer: false, destinar: false, texto: r.texto,
                faltan: (r.datos || {}).faltan || [], planes: null};
        }
        return null;
    }

    function consultaDeDocumentos(estado, pagina) {
        const consulta = {estado: FILTROS.indexOf(estado) !== -1 ? estado : 'pendiente'};
        const n = Number(pagina);
        if (n > 1 && Math.floor(n) === n) consulta.pagina = String(n);
        return consulta;
    }

    function nombreDelComprobante(d) {
        return (d.tipo_nombre || COMPROBANTES[d.tipo] || d.tipo || 'Comprobante') + ' ' + (d.numero || '');
    }

    /* La verificación en el SRI (`verificacion {estado, nombre, bloquea}`, I3): su nombre, el del modelo (distingue
       «rechazo anterior»). */
    function textoDeVerificacion(d) {
        const v = d.verificacion;
        if (v && typeof v === 'object') return v.nombre || v.texto || v.estado || null;
        return typeof v === 'string' && v ? v : null;
    }

    /* Una fila de la lista: lo que se pinta y qué botones lleva. `puedeDestinar`: la acción `destinar` de la función
       (anular un vínculo pide lo mismo; el documento puede traer `capacidades.anular` propia). */
    function filaDeDocumento(d, puedeDestinar, formato) {
        const destino = d.destino || null;
        const cap = d.capacidades || {};
        const tercero = d.tercero || {};
        const candidatos = Array.isArray(d.candidatos) ? d.candidatos : [];
        return {
            id: d.id, comprobante: nombreDelComprobante(d).trim(), fecha: formato.fecha(d.fecha_emision),
            tercero: [tercero.nombre, tercero.identificacion].filter(Boolean).join(' · ') || '—',
            total: formato.importe(d.total), clave: d.clave_acceso || '',
            destino: destino ? {vinculo: destino.id, codigo: destino.destino, nombre: nombreDe(DESTINOS, destino.destino),
                auxiliar: destino.auxiliar_id || null} : null,
            candidatos: candidatos.length, exacto: candidatos.some(function (c) { return !!c.exacto; }),
            destinar: !destino && !!puedeDestinar && cap.destinar !== false,
            anular: !!destino && !!puedeDestinar && (cap.anular === undefined ? true : !!cap.anular),
            verificacion: textoDeVerificacion(d), bloquea: !!(d.verificacion && d.verificacion.bloquea),
            bloqueo: d.bloqueo && d.bloqueo.texto ? d.bloqueo.texto : null,
            url: URL_DOCUMENTO.replace('{id}', encodeURIComponent(String(d.id)))
        };
    }

    /* Los destinos que admite el documento, con su efecto previsto: los que dice el servidor (`destinos`, por su fecha y
       su tipo; vacío si ya tiene destino o está bloqueado) y, si no los dice, consulta y la reconstrucción cuando trae su
       efecto. Un auxiliar de la apertura, además, solo si hay candidatos (sin ninguno no hay qué elegir). */
    function destinosPosibles(d) {
        const efectos = d.efectos_previstos || {};
        const candidatos = Array.isArray(d.candidatos) ? d.candidatos : [];
        const delServidor = Array.isArray(d.destinos) ? d.destinos : null;
        return DESTINOS.filter(function (p) {
            if (delServidor && delServidor.indexOf(p[0]) === -1) return false;
            if (p[0] === 'auxiliar_apertura') return candidatos.length > 0;
            if (p[0] === 'reconstruccion') return !!efectos.reconstruccion;
            return true;
        }).map(function (p) {
            return {valor: p[0], nombre: p[1], efecto: efectos[p[0]] || ''};
        });
    }

    /* Un candidato de la cartera inicial: su auxiliar, su cuenta, el documento y el tercero, el saldo inicial y por qué
       coincide (`texto` del servidor; si no, las `razones`). */
    function textoDelCandidato(c, formato) {
        const cuenta = c.cuenta ? [c.cuenta.codigo, c.cuenta.nombre].filter(Boolean).join(' ') : '';
        const documento = c.documento && c.documento.numero ? 'documento ' + c.documento.numero : '';
        const tercero = c.tercero && c.tercero.nombre ? c.tercero.nombre : '';
        const razones = c.texto ? [c.texto] : (Array.isArray(c.razones) ? c.razones : [c.razones]).filter(Boolean).map(function (r) {
            return typeof r === 'object' ? (r.texto || r.codigo || '') : String(r);
        }).filter(Boolean);
        return ['Auxiliar N.º ' + c.auxiliar_id, cuenta, documento, tercero, 'saldo inicial ' + formato.importe(c.saldo_inicial)]
            .filter(Boolean).join(' · ') + (c.exacto && !c.texto ? ' · coincide la clave de acceso' : '')
            + (razones.length ? ' · ' + razones.join(', ') : '');
    }

    function candidatoDe(d, auxiliarId) {
        const id = Number(auxiliarId);
        return (Array.isArray(d.candidatos) ? d.candidatos : []).filter(function (c) { return Number(c.auxiliar_id) === id; })[0] || null;
    }

    /* Si el formulario debe pedir la confirmación de la coincidencia: el auxiliar elegido no coincide por clave. */
    function pideCoincidencia(d, destino, auxiliarId) {
        if (destino !== 'auxiliar_apertura') return false;
        const c = candidatoDe(d, auxiliarId);
        return !!c && !c.exacto;
    }

    /* El cuerpo de POST historico/<doc>/destino/ (sin la clave, que pone el clavero): `{destino, auxiliar_id?,
       confirmar_coincidencia?, nota?}`. */
    function datosDelDestino(v, d) {
        const datos = {destino: v.destino || ''};
        if (v.destino === 'auxiliar_apertura') {
            if (v.auxiliar_id !== undefined && v.auxiliar_id !== null && v.auxiliar_id !== '') datos.auxiliar_id = Number(v.auxiliar_id);
            if (pideCoincidencia(d, v.destino, v.auxiliar_id)) datos.confirmar_coincidencia = !!v.confirmar_coincidencia;
        }
        const nota = v.nota === undefined || v.nota === null ? '' : String(v.nota).trim();
        if (nota) datos.nota = nota;
        return datos;
    }

    /* Lo que la pantalla hace con un rechazo de destinar o anular: `{errores, texto, detalle, candidatos, estado}`; null si
       es de los que pinta la caja de mensajes común. */
    function rechazoDelDocumento(r, licencia) {
        const datos = r.datos || {};
        if (r.tipo === 'validacion') return {errores: r.errores || {}, texto: r.texto, detalle: [], candidatos: null, estado: null};
        if (r.tipo === 'conflicto' && r.codigo === 'candidato_ambiguo') {
            return {errores: {}, texto: r.texto || TEXTOS.ambiguo, detalle: [], candidatos: datos.candidatos || null, estado: null};
        }
        if (r.tipo === 'conflicto' && r.codigo === 'auxiliar_no_coincide') {
            // Lo que el XML dice distinto de lo escrito en el auxiliar: los del auxiliar elegido, a su campo; el resto
            // (naturaleza, tercero, tipo, número, campos ya escritos), como lista bajo el mensaje.
            const errores = {}, detalle = [];
            Object.keys(r.errores || {}).forEach(function (campo) {
                const textos = [].concat(r.errores[campo]).map(String);
                if (campo === 'auxiliar_id') errores.auxiliar_id = textos;
                else detalle.push.apply(detalle, textos);
            });
            return {errores: errores, texto: r.texto || TEXTOS.no_coincide, detalle: detalle, candidatos: null, estado: null};
        }
        // Sin plan Ilimitado o Multiempresa (p. ej. el plan cambió en otra pestaña): la sección entera pasa a ese estado.
        if (r.tipo === 'licencia') return {errores: {}, texto: r.texto, detalle: [], candidatos: null, estado: estadoDelRechazo(r, licencia)};
        if (r.tipo === 'datos') {
            const faltan = (datos.faltan || []).map(function (d) { return d.texto; }).filter(Boolean);
            return {errores: {}, texto: r.texto, detalle: faltan, candidatos: null, estado: null};
        }
        // El permiso de destinar, un estado que cambió, la clave usada, rango solapado…: en el formulario, sin tapar la lista.
        if (['permiso', 'conflicto', 'estado', 'version'].indexOf(r.tipo) !== -1) {
            return {errores: {}, texto: r.texto, detalle: [], candidatos: null, estado: null};
        }
        return null;
    }

    function textoDelDestino(respuesta, d) {
        const datos = respuesta || {};
        if (datos.repetido) return TEXTOS.repetido;
        const vinculo = datos.vinculo || {};
        let texto = poner(TEXTOS.destinado, {documento: nombreDelComprobante(d).trim(), destino: nombreDe(DESTINOS, vinculo.destino)});
        const revision = datos.revision || null;
        if (revision && revision.texto) texto += ' ' + revision.texto;
        else if (revision && revision.estado === 'aprobado') texto += ' ' + TEXTOS.revision_aprobada;
        return texto;
    }

    /* Cuántos hay sin destino y con destino (`resumen` de la lista) y lo que falta para destinar (`faltan`: inicio
       contable, apertura confirmada; la lista se ve igual). */
    function resumenDeLaLista(lista) {
        const r = (lista || {}).resumen;
        const conteo = r ? poner(TEXTOS.resumen, {pendientes: r.pendientes, destinados: r.destinados}) : '';
        return {conteo: conteo, faltan: ((lista || {}).faltan || []).filter(function (d) { return d && d.texto; })};
    }

    function paginas(paginacion) {
        const p = paginacion || {};
        const pagina = Number(p.pagina) || 1, total = Number(p.paginas) || 1;
        return {pagina: pagina, paginas: total, anterior: pagina > 1 ? Math.min(pagina - 1, total) : null,
            siguiente: pagina < total ? pagina + 1 : null,
            texto: poner(TEXTOS.documentos, {n: Number(p.total) || 0, pagina: pagina, paginas: total})};
    }

    /* La consulta de la URL (`?anio=&estado=&pagina=`), sin la empresa ni lo que no es de esta pantalla. */
    function consultaDesde(busqueda) {
        const salida = {};
        String(busqueda || '').replace(/^\?/, '').split('&').forEach(function (par) {
            if (!par) return;
            const i = par.indexOf('=');
            const clave = i === -1 ? par : par.slice(0, i);
            let valor = i === -1 ? '' : par.slice(i + 1).replace(/\+/g, ' ');
            try { valor = decodeURIComponent(valor); } catch (_) { /* un «%» suelto queda como texto */ }
            if (['anio', 'estado', 'pagina'].indexOf(clave) !== -1 && valor.trim()) salida[clave] = valor.trim();
        });
        return salida;
    }

    function busquedaDe(consulta) {
        const partes = Object.keys(consulta).filter(function (k) {
            return consulta[k] !== null && consulta[k] !== undefined && consulta[k] !== '';
        }).map(function (k) { return encodeURIComponent(k) + '=' + encodeURIComponent(consulta[k]); });
        return partes.length ? '?' + partes.join('&') : '';
    }

    // ---------------------------------------------------------------- la pantalla

    function pantalla(fp, raiz, ventana) {
        const f = fp.formato;
        const n = fp.nodo;
        const $ = function (selector) { return raiz.querySelector(selector); };
        const funciones = fp.pagina.funciones || {};
        const licencia = fp.pagina.licencia || {};
        const cargando = $('[data-fp-cargando]');
        const seccionInicio = $('[data-fp-inicio]'), configuracionDl = $('[data-fp-configuracion]'), sinInicio = $('[data-fp-sin-inicio]');
        const docEstado = $('[data-fp-documentos-estado]'), docFiltro = $('[data-fp-filtro-documentos]');
        const docResumen = $('[data-fp-documentos-resumen]'), docLista = $('[data-fp-documentos]');
        const docPaginas = $('[data-fp-paginacion]'), docAnterior = $('[data-fp-anterior]'), docSiguiente = $('[data-fp-siguiente]');
        const docPagina = $('[data-fp-pagina]');
        const docPanel = $('[data-fp-documento]'), docTitulo = $('[data-fp-documento-titulo]'), docDatos = $('[data-fp-documento-datos]');
        const formDestino = $('[data-fp-destino]'), destinos = $('[data-fp-destinos]'), campoAuxiliar = $('[data-fp-campo-auxiliar]');
        const campoCoincidencia = $('[data-fp-campo-coincidencia]'), mensajeDestino = $('[data-fp-destino-mensaje]');
        const formAnular = $('[data-fp-anular]'), mensajeAnular = $('[data-fp-anular-mensaje]');
        const cerrarDocumento = $('[data-fp-documento-cerrar]');
        const seccionGuarda = $('[data-fp-guarda-seccion]'), guardaEstado = $('[data-fp-guarda-estado]');
        const formGuarda = $('[data-fp-guarda]'), mensajeGuarda = $('[data-fp-guarda-mensaje]');
        const formAnio = $('[data-fp-anio]'), ambitosCaja = $('[data-fp-ambitos]'), sinCobertura = $('[data-fp-sin-cobertura]');
        const mesesVacio = $('[data-fp-meses-vacio]'), meses = $('[data-fp-meses]');
        const panelMes = $('[data-fp-mes]'), mesTitulo = $('[data-fp-mes-titulo]'), mesDatos = $('[data-fp-mes-datos]');
        const mesHechos = $('[data-fp-mes-hechos]'), mesContradicen = $('[data-fp-mes-contradicen]'), mesLectura = $('[data-fp-mes-lectura]');
        const formDeclarar = $('[data-fp-declarar]'), mensajeDeclarar = $('[data-fp-declarar-mensaje]');
        const cerrarMes = $('[data-fp-mes-cerrar]');

        const desdeLaUrl = consultaDesde(ventana.location && ventana.location.search);
        const estado = {
            cobertura: null, configuracion: null, anioActual: null, anio: desdeLaUrl.anio || null, abierto: null,
            documentos: estadoDeDocumentos(funciones, licencia), lista: null,
            filtro: FILTROS.indexOf(desdeLaUrl.estado) !== -1 ? desdeLaUrl.estado : 'pendiente',
            pagina: Number(desdeLaUrl.pagina) > 1 ? Number(desdeLaUrl.pagina) : 1, documento: null, radios: []
        };
        let claveroDestino = fp.clavero(fp.pagina.clave_sugerida);
        let claveroAnular = fp.clavero();

        function campo(formulario, nombre) {
            return formulario && formulario.elements ? formulario.elements[nombre] : null;
        }
        function vaciar(nodo) {
            if (nodo) nodo.textContent = '';
        }
        function mostrar(nodo, visible) {
            if (nodo) nodo.hidden = !visible;
        }
        function enfocar(nodo) {
            if (!nodo) return;
            if (typeof nodo.scrollIntoView === 'function') nodo.scrollIntoView({block: 'start'});
            if (typeof nodo.focus === 'function') nodo.focus();
        }
        function caja(nodo, texto, tipo, detalle) {
            fp.avisar(texto, tipo, {caja: nodo, detalle: detalle});
        }
        function datos(dl, filas) {
            vaciar(dl);
            filas.forEach(function (fila) {
                dl.appendChild(n('dt', {text: fila[0]}));
                dl.appendChild(n('dd', {text: fila[1]}));
            });
        }
        function recordarEnLaUrl() {
            if (!ventana.history || typeof ventana.history.replaceState !== 'function' || !ventana.location) return;
            const consulta = {anio: estado.anio && estado.anio !== estado.anioActual ? estado.anio : null,
                estado: estado.filtro !== 'pendiente' ? estado.filtro : null, pagina: estado.pagina > 1 ? estado.pagina : null};
            ventana.history.replaceState(null, '', ventana.location.pathname + busquedaDe(consulta));
        }

        // ------------------------------------------------------------ inicio, guarda y cobertura

        function pintarInicio() {
            const c = estado.configuracion;
            mostrar(seccionInicio, true);
            datos(configuracionDl, resumenDelInicio(c, f));
            mostrar(configuracionDl, !!c);
            vaciar(sinInicio);
            if (!c) {
                sinInicio.appendChild(n('p', {text: TEXTOS.sin_inicio}));
                sinInicio.appendChild(n('a', {class: 'btn btn-outline-primary', href: fp.paginaUrl('apertura'), text: TEXTOS.ir_a_la_apertura}));
            }
            mostrar(sinInicio, !c);
        }

        function pintarGuarda() {
            const c = estado.configuracion;
            mostrar(seccionGuarda, !!c);
            if (!c) return;
            guardaEstado.textContent = textoDeLaGuarda(c, f);
            const puede = puedeCambiarLaGuarda(funciones, c);
            mostrar(formGuarda, puede);
            if (puede && formGuarda.getAttribute('aria-busy') !== 'true') {
                const activa = campo(formGuarda, 'activa');
                if (activa) activa.checked = !!c.guarda_importacion;
            }
        }

        function pintarAmbitos() {
            vaciar(ambitosCaja);
            const lista = ambitosDeLaApertura((estado.cobertura || {}).ambitos);
            mostrar(ambitosCaja, lista.length > 0);
            if (!lista.length) return;
            ambitosCaja.appendChild(n('h3', {class: 'h6', text: 'Cobertura de la apertura por ámbito'}));
            ambitosCaja.appendChild(n('ul', {class: 'fp-work-list fp-historico-ambitos'}, lista.map(function (a) {
                return n('li', {'data-ambito': a.codigo}, [
                    n('span', {class: 'fp-historico-ambito', text: a.nombre}), ' ',
                    n('span', {class: 'fp-work-tag', 'data-state': a.estado, text: a.etiqueta}),
                    a.causas.length ? n('ul', {class: 'fp-historico-causas'}, a.causas.map(function (t) { return n('li', {text: t}); })) : null
                ]);
            })));
            const noAplican = (estado.cobertura || {}).no_aplican || [];
            if (noAplican.length) {
                ambitosCaja.appendChild(n('p', {class: 'text-muted', text: 'No aplican: ' + noAplican.map(function (d) {
                    return d.ambito + (d.nota ? ' (' + d.nota + ')' : '');
                }).join('; ') + '.'}));
            }
        }

        function pintarMeses() {
            const cobertura = estado.cobertura || {};
            const capacidades = cobertura.capacidades || {};
            vaciar(meses);
            const filas = filasDeMeses(cobertura.periodos, capacidades, f);
            const sinTexto = textoSinCobertura(cobertura, f);
            sinCobertura.textContent = sinTexto;
            mostrar(sinCobertura, !!sinTexto);
            vaciar(mesesVacio);
            if (!filas.length) {
                if (estado.configuracion) {
                    mesesVacio.textContent = poner(TEXTOS.sin_meses, {desde: f.fecha(estado.configuracion.contabilidad_desde)});
                }
                mostrar(mesesVacio, !!estado.configuracion);
                return;
            }
            mostrar(mesesVacio, false);
            const cabecera = n('tr', {}, [n('th', {scope: 'col', text: 'Mes'})].concat(AMBITOS.map(function (a) {
                return n('th', {scope: 'col', text: a[1]});
            })));
            const cuerpo = filas.map(function (fila) {
                return n('tr', {'data-mes': fila.mes}, [n('td', {'data-label': 'Mes', class: 'fp-historico-mes-nombre', text: fila.nombre})]
                    .concat(fila.celdas.map(function (c) {
                        const abierto = estado.abierto && estado.abierto.mes === fila.mes && estado.abierto.ambito === c.ambito;
                        return n('td', {'data-label': c.nombre, 'data-ambito': c.ambito, 'data-estado': c.estado}, [
                            n('span', {class: 'fp-work-tag', 'data-state': c.estado, text: c.etiqueta}),
                            c.fuente ? n('small', {class: 'fp-historico-fuente', text: c.fuente}) : null,
                            c.contradicen ? n('small', {class: 'fp-historico-impide', text: TEXTOS.no_conciliable}) : null,
                            n('button', {type: 'button', class: 'btn btn-link btn-sm fp-historico-abrir', 'data-accion': c.accion.toLowerCase(),
                                'aria-pressed': abierto ? 'true' : 'false',
                                'aria-label': c.accion + ' ' + c.nombre.toLowerCase() + ' de ' + fila.nombre, text: c.accion,
                                onclick: function () { abrirMes(fila.mes, c.ambito); }})
                        ]);
                    })));
            });
            meses.appendChild(n('div', {class: 'table-responsive'}, [n('table', {class: 'table table-sm fp-work-cards fp-historico-meses'}, [
                n('caption', {class: 'sr-only', text: 'Cobertura de cada mes y ámbito'}),
                n('thead', {}, [cabecera]), n('tbody', {}, cuerpo)])]));
        }

        function declaracionDe(mes, ambito) {
            const periodo = ((estado.cobertura || {}).periodos || []).filter(function (p) { return p.mes === mes; })[0];
            return periodo ? (periodo.ambitos || {})[ambito] || null : null;
        }

        function pintarContradicciones(declaracion) {
            const fuente = campo(formDeclarar, 'fuente_tipo');
            const lista = contradiccionesPara(declaracion, fuente && !formDeclarar.hidden ? fuente.value : (declaracion || {}).fuente_tipo);
            vaciar(mesContradicen);
            if (lista.length) {
                mesContradicen.appendChild(n('p', {class: 'mb-1', text: TEXTOS.contradicen}));
                mesContradicen.appendChild(n('ul', {class: 'mb-0'}, lista.map(function (c) {
                    return n('li', {'data-contradice': c.codigo, text: c.texto});
                })));
            }
            mostrar(mesContradicen, lista.length > 0);
        }

        /* Abre el panel de un ámbito en un mes. `conservar`: deja lo escrito en el formulario (409 `version`). */
        function abrirMes(mes, ambito, conservar) {
            const cobertura = estado.cobertura || {};
            const declaracion = declaracionDe(mes, ambito);
            const detalle = detalleDelMes(declaracion, ambito, mes, cobertura.capacidades, f);
            const mismo = estado.abierto && estado.abierto.mes === mes && estado.abierto.ambito === ambito;
            estado.abierto = {mes: mes, ambito: ambito};
            mesTitulo.textContent = detalle.titulo;
            datos(mesDatos, detalle.datos);
            vaciar(mesHechos);
            detalle.hechos.forEach(function (h) {
                mesHechos.appendChild(n('li', {'data-hecho': h.codigo}, [n('span', {text: h.nombre + ': '}), n('b', {text: h.valor})]));
            });
            // Con el plan vencido nadie declara: se dice por qué con el texto de la licencia.
            mesLectura.textContent = detalle.lectura && licencia.solo_consulta && licencia.texto ? licencia.texto : (detalle.lectura || '');
            mostrar(mesLectura, !!detalle.lectura);
            mostrar(formDeclarar, detalle.editable);
            if (detalle.editable) {
                Array.prototype.forEach.call((campo(formDeclarar, 'estado') || {}).options || [], function (o) {
                    const ofrecida = detalle.opciones.indexOf(o.value) !== -1;
                    o.hidden = !ofrecida;
                    o.disabled = !ofrecida;
                });
                const v = detalle.valores;
                if (!(conservar && mismo)) {
                    fp.quitarErrores(formDeclarar);
                    caja(mensajeDeclarar, '');
                    ['mes', 'ambito', 'estado', 'fuente_tipo', 'fuente', 'causas'].forEach(function (nombre) {
                        const c = campo(formDeclarar, nombre);
                        if (c) c.value = v[nombre];
                    });
                }
                const version = campo(formDeclarar, 'version');
                if (version) version.value = String(v.version);
            }
            pintarContradicciones(declaracion);
            mostrar(panelMes, true);
            pintarMeses();
            if (!conservar) enfocar(panelMes);
        }

        function cerrarElMes() {
            estado.abierto = null;
            mostrar(panelMes, false);
            pintarMeses();
        }

        function pintarCobertura() {
            pintarInicio();
            pintarGuarda();
            pintarAmbitos();
            const anio = campo(formAnio, 'anio');
            if (anio) {
                anio.value = String((estado.cobertura || {}).anio || '');
                const posibles = anios(estado.configuracion, estado.anioActual);
                if (posibles.length && estado.anioActual) {
                    anio.setAttribute('min', String(posibles[0]));
                    anio.setAttribute('max', String(posibles[posibles.length - 1]));
                }
            }
            mostrar(formAnio, !!estado.configuracion);
            if (estado.abierto && declaracionDe(estado.abierto.mes, estado.abierto.ambito)) {
                abrirMes(estado.abierto.mes, estado.abierto.ambito, true);
            } else {
                estado.abierto = null;
                mostrar(panelMes, false);
                pintarMeses();
            }
        }

        async function leerCobertura(anio) {
            const r = await fp.leer(ruta('cobertura'), anio ? {anio: anio} : {});
            mostrar(cargando, false);
            if (!r.ok) {
                if (r.tipo === 'validacion') {
                    const sueltos = fp.pintarErrores(formAnio, r.errores);
                    fp.avisar(r.texto, 'error', {detalle: sueltos});
                    if (estado.cobertura || !anio) return r;
                    estado.anio = null;
                    return leerCobertura(null);   // un ?anio= que no vale en la URL: el año en curso
                }
                fp.avisarDe(r);
                return r;
            }
            fp.quitarErrores(formAnio);
            estado.cobertura = r.datos;
            estado.configuracion = r.datos.configuracion || null;
            if (!anio) estado.anioActual = r.datos.anio;   // sin `anio`, GET responde el año en curso
            estado.anio = r.datos.anio;
            pintarCobertura();
            recordarEnLaUrl();
            return r;
        }

        formAnio.addEventListener('submit', function (evento) {
            evento.preventDefault();
            fp.ocupado(formAnio, function () {
                const anio = String((campo(formAnio, 'anio') || {}).value || '').trim();
                estado.abierto = null;
                return leerCobertura(anio || null);
            });
        });

        const fuenteTipo = campo(formDeclarar, 'fuente_tipo');
        if (fuenteTipo) {
            fuenteTipo.addEventListener('change', function () {
                if (estado.abierto) pintarContradicciones(declaracionDe(estado.abierto.mes, estado.abierto.ambito));
            });
        }

        formDeclarar.addEventListener('submit', function (evento) {
            evento.preventDefault();
            if (!estado.abierto) return;
            const valores = {};
            ['mes', 'ambito', 'version', 'estado', 'fuente_tipo', 'fuente', 'causas'].forEach(function (nombre) {
                valores[nombre] = (campo(formDeclarar, nombre) || {}).value;
            });
            const abierto = estado.abierto;
            fp.ocupado(formDeclarar, async function () {
                caja(mensajeDeclarar, '');
                const r = await fp.enviar(ruta('cobertura'), datosDeLaDeclaracion(valores));
                if (r.ok) {
                    estado.cobertura = conMes(estado.cobertura, r.datos.periodo);
                    abrirMes(abierto.mes, abierto.ambito);
                    caja(mensajeDeclarar, poner(TEXTOS.declarada, {ambito: nombreDelAmbito(abierto.ambito).toLowerCase(),
                        mes: f.mes(abierto.mes), estado: nombreDelEstado((r.datos.declaracion || {}).estado).toLowerCase()}), 'exito');
                    return;
                }
                const rechazo = rechazoDeLaDeclaracion(r);
                if (!rechazo) {
                    fp.avisarDe(r);
                    return;
                }
                if (rechazo.periodo) {
                    estado.cobertura = conMes(estado.cobertura, rechazo.periodo);
                    abrirMes(abierto.mes, abierto.ambito, true);
                }
                const sueltos = fp.pintarErrores(formDeclarar, rechazo.errores);
                caja(mensajeDeclarar, rechazo.texto, rechazo.periodo ? 'aviso' : 'error', rechazo.detalle.concat(sueltos));
                if (!Object.keys(rechazo.errores).length) enfocar(mensajeDeclarar);
            });
        });

        if (cerrarMes) cerrarMes.addEventListener('click', cerrarElMes);

        formGuarda.addEventListener('submit', function (evento) {
            evento.preventDefault();
            const valores = {activa: !!(campo(formGuarda, 'activa') || {}).checked, motivo: (campo(formGuarda, 'motivo') || {}).value};
            fp.ocupado(formGuarda, async function () {
                caja(mensajeGuarda, '');
                const r = await fp.enviar(ruta('guarda'), datosDeLaGuarda(estado.configuracion, valores));
                if (r.ok) {
                    fp.quitarErrores(formGuarda);
                    estado.configuracion = r.datos.configuracion;
                    if (estado.cobertura) estado.cobertura = Object.assign({}, estado.cobertura, {configuracion: r.datos.configuracion});
                    if (r.datos.cambiada) {
                        const motivo = campo(formGuarda, 'motivo');
                        if (motivo) motivo.value = '';
                    }
                    pintarInicio();
                    pintarGuarda();
                    caja(mensajeGuarda, textoDelCambioDeLaGuarda(r.datos), r.datos.cambiada ? 'exito' : 'info');
                    return;
                }
                if (r.tipo === 'version' && r.datos && r.datos.configuracion) {
                    estado.configuracion = r.datos.configuracion;   // la de ahora; lo escrito se conserva
                    pintarInicio();
                    guardaEstado.textContent = textoDeLaGuarda(estado.configuracion, f);
                    caja(mensajeGuarda, r.texto, 'aviso');
                    return;
                }
                if (r.tipo === 'validacion') {
                    const sueltos = fp.pintarErrores(formGuarda, r.errores);
                    caja(mensajeGuarda, r.texto, 'error', sueltos);
                    return;
                }
                if (r.tipo === 'permiso' || r.tipo === 'datos' || r.tipo === 'licencia') {
                    caja(mensajeGuarda, r.texto, 'error');
                    return;
                }
                fp.avisarDe(r);
            });
        });

        // ------------------------------------------------------------ documentos anteriores al corte

        function pintarEstadoDeDocumentos() {
            const e = estado.documentos;
            vaciar(docEstado);
            const visible = !e.leer;
            mostrar(docEstado, visible);
            mostrar(docFiltro, e.leer);
            if (!visible) return;
            docEstado.setAttribute('data-fp-acceso', e.estado);
            docEstado.appendChild(n('p', {class: 'mb-0', text: e.texto || TEXTOS.licencia}));
            if (e.faltan && e.faltan.length) {
                docEstado.appendChild(n('ul', {class: 'mb-0 mt-2'}, e.faltan.map(function (d) {
                    return n('li', {'data-falta': d.codigo}, [d.url ? n('a', {href: d.url, text: d.texto}) : d.texto]);
                })));
            }
            if (e.planes) docEstado.appendChild(n('a', {class: 'btn btn-outline-primary mt-2', href: e.planes, text: TEXTOS.ver_planes}));
            vaciar(docLista);
            mostrar(docResumen, false);
            mostrar(docPaginas, false);
            cerrarElDocumento();
        }

        function pintarDocumentos() {
            const lista = estado.lista || {};
            const documentos = lista.documentos || [];
            vaciar(docLista);
            const p = paginas(lista.paginacion);
            const resumen = resumenDeLaLista(lista);
            docResumen.textContent = [resumen.conteo, documentos.length || p.pagina > 1 ? p.texto : TEXTOS.sin_documentos[estado.filtro]]
                .filter(Boolean).join(' · ');
            if (resumen.faltan.length) {
                docLista.appendChild(n('div', {class: 'alert alert-info', role: 'status', 'data-fp-faltan': true},
                    [n('ul', {class: 'mb-0'}, resumen.faltan.map(function (d) {
                        return n('li', {'data-falta': d.codigo}, [d.url ? n('a', {href: d.url, text: d.texto}) : d.texto]);
                    }))]));
            }
            mostrar(docResumen, true);
            mostrar(docPaginas, p.paginas > 1 || p.pagina > 1);
            docPagina.textContent = 'Página ' + p.pagina + ' de ' + p.paginas;
            docAnterior.disabled = p.anterior === null;
            docSiguiente.disabled = p.siguiente === null;
            if (!documentos.length) return;
            const filas = documentos.map(function (d) {
                const fila = filaDeDocumento(d, estado.documentos.destinar, f);
                const accion = fila.destinar ? 'Destinar' : fila.anular ? 'Anular el vínculo' : 'Ver';
                return n('tr', {'data-documento': String(fila.id)}, [
                    n('td', {'data-label': 'Comprobante'}, [n('a', {href: fila.url, text: fila.comprobante}),
                        fila.bloquea && fila.verificacion ? n('small', {class: 'd-block', text: fila.verificacion}) : null,
                        fila.bloqueo ? n('small', {class: 'd-block fp-historico-bloqueo', 'data-fp-bloqueo': true, text: fila.bloqueo}) : null]),
                    n('td', {'data-label': 'Emisión', class: 'fp-historico-fecha', text: fila.fecha}),
                    n('td', {'data-label': 'Tercero', text: fila.tercero}),
                    n('td', {'data-label': 'Total', class: 'text-right fp-work-money', text: fila.total}),
                    n('td', {'data-label': 'Destino'}, [fila.destino
                        ? n('span', {class: 'fp-work-tag', 'data-state': 'vinculada', text: fila.destino.nombre})
                        : n('span', {class: 'fp-work-tag', 'data-state': 'pendiente', text: TEXTOS.sin_destino}),
                    !fila.destino && fila.candidatos ? n('small', {class: 'd-block', text: fila.candidatos + ' auxiliar(es) posible(s)'
                        + (fila.exacto ? ', uno por clave de acceso' : '')}) : null]),
                    n('td', {'data-label': 'Acción'}, [n('button', {type: 'button', class: 'btn btn-outline-primary btn-sm',
                        'data-accion': fila.destinar ? 'destinar' : fila.anular ? 'anular' : 'ver', text: accion,
                        onclick: function () { abrirDocumento(d); }})])
                ]);
            });
            docLista.appendChild(n('div', {class: 'table-responsive'}, [n('table', {class: 'table table-sm fp-work-cards fp-historico-documentos'}, [
                n('caption', {class: 'sr-only', text: 'Documentos importados anteriores al corte'}),
                n('thead', {}, [n('tr', {}, ['Comprobante', 'Emisión', 'Tercero', 'Total', 'Destino', 'Acción'].map(function (t) {
                    return n('th', {scope: 'col', text: t});
                }))]),
                n('tbody', {}, filas)])]));
        }

        async function leerDocumentos() {
            if (!estado.documentos.leer) {
                pintarEstadoDeDocumentos();
                return null;
            }
            const r = await fp.leer(ruta('historico'), consultaDeDocumentos(estado.filtro, estado.pagina));
            if (!r.ok) {
                const comoEstado = estadoDelRechazo(r, licencia);
                if (comoEstado) {
                    estado.documentos = comoEstado;
                    pintarEstadoDeDocumentos();
                    return r;
                }
                if (r.tipo === 'validacion' && estado.pagina > 1) {   // una ?pagina= que no vale: la primera
                    estado.pagina = 1;
                    return leerDocumentos();
                }
                fp.avisarDe(r);
                return r;
            }
            estado.lista = r.datos;
            pintarEstadoDeDocumentos();
            pintarDocumentos();
            recordarEnLaUrl();
            return r;
        }

        function ponerDestinos(d, elegido) {
            vaciar(destinos);
            estado.radios = destinosPosibles(d).map(function (p, i) {
                const id = 'fpHistoricoDestino' + i;
                const radio = n('input', {type: 'radio', class: 'form-check-input', name: 'destino', id: id, value: p.valor,
                    checked: p.valor === elegido, onchange: function () { alCambiarElDestino(d); }});
                destinos.appendChild(n('div', {class: 'form-check'}, [radio,
                    n('label', {class: 'form-check-label', for: id}, [n('b', {text: p.nombre}),
                        p.efecto ? n('small', {class: 'd-block text-muted', text: p.efecto}) : null])]));
                return radio;
            });
        }

        function ponerCandidatos(d) {
            const select = campo(formDestino, 'auxiliar_id');
            if (!select) return;
            vaciar(select);
            const candidatos = Array.isArray(d.candidatos) ? d.candidatos : [];
            if (candidatos.length !== 1) select.appendChild(n('option', {value: '', text: 'Elige el auxiliar'}));
            candidatos.forEach(function (c) {
                select.appendChild(n('option', {value: String(c.auxiliar_id), text: textoDelCandidato(c, f)}));
            });
            if (candidatos.length === 1) select.value = String(candidatos[0].auxiliar_id);
        }

        function destinoElegido() {
            const marcado = estado.radios.filter(function (r) { return r.checked; })[0];
            return marcado ? marcado.value : '';
        }

        function alCambiarElDestino(d) {
            const destino = destinoElegido();
            mostrar(campoAuxiliar, destino === 'auxiliar_apertura');
            mostrar(campoCoincidencia, pideCoincidencia(d, destino, (campo(formDestino, 'auxiliar_id') || {}).value));
        }

        function abrirDocumento(d) {
            const fila = filaDeDocumento(d, estado.documentos.destinar, f);
            const otro = !estado.documento || estado.documento.id !== d.id;
            estado.documento = d;
            docTitulo.textContent = fila.comprobante;
            const filas = [['Emisión', fila.fecha], ['Tercero', fila.tercero], ['Total', fila.total]];
            if (fila.clave) filas.push(['Clave de acceso', fila.clave]);
            if (d.clasificacion) filas.push(['Clasificación', CLASIFICACIONES[d.clasificacion] || d.clasificacion]);
            if (fila.verificacion) filas.push(['Verificación en el SRI', fila.verificacion]);
            if (fila.bloqueo) filas.push(['No se destina', fila.bloqueo]);
            if (d.destino) {
                filas.push(['Destino', fila.destino.nombre + (d.destino.auxiliar_id ? ' · auxiliar N.º ' + d.destino.auxiliar_id : '')]);
                if (d.destino.coincidencia) filas.push(['Coincidencia', COINCIDENCIAS[d.destino.coincidencia] || d.destino.coincidencia]);
                if (d.destino.decidido_por || d.destino.decidido_en) {
                    filas.push(['Decidido', [d.destino.decidido_por, f.fechaHora(d.destino.decidido_en)].filter(Boolean).join(' · ')]);
                }
            }
            datos(docDatos, filas);
            if (otro) {
                claveroDestino = fp.clavero();
                claveroAnular = fp.clavero();
                fp.quitarErrores(formDestino);
                fp.quitarErrores(formAnular);
                caja(mensajeDestino, '');
                caja(mensajeAnular, '');
                const nota = campo(formDestino, 'nota');
                if (nota) nota.value = '';
                const motivo = campo(formAnular, 'motivo');
                if (motivo) motivo.value = '';
                const coincidencia = campo(formDestino, 'confirmar_coincidencia');
                if (coincidencia) coincidencia.checked = false;
            }
            if (fila.destinar) {
                const anterior = otro ? '' : destinoElegido();
                const posibles = destinosPosibles(d).map(function (p) { return p.valor; });
                ponerDestinos(d, posibles.indexOf(anterior) !== -1 ? anterior : (posibles.length === 1 ? posibles[0] : ''));
                if (otro) ponerCandidatos(d);
                alCambiarElDestino(d);
            }
            mostrar(formDestino, fila.destinar);
            mostrar(formAnular, fila.anular);
            mostrar(docPanel, true);
            enfocar(docPanel);
        }

        function cerrarElDocumento() {
            estado.documento = null;
            mostrar(docPanel, false);
        }

        const selectAuxiliar = campo(formDestino, 'auxiliar_id');
        if (selectAuxiliar) {
            selectAuxiliar.addEventListener('change', function () {
                if (estado.documento) alCambiarElDestino(estado.documento);
            });
        }
        if (cerrarDocumento) cerrarDocumento.addEventListener('click', cerrarElDocumento);

        function alRechazarDelDocumento(r, formulario, mensaje) {
            const rechazo = rechazoDelDocumento(r, licencia);
            if (!rechazo) {
                fp.avisarDe(r);
                return;
            }
            if (rechazo.estado) {   // licencia: es el estado de la sección, no un error del formulario
                estado.documentos = rechazo.estado;
                pintarEstadoDeDocumentos();
                return;
            }
            if (rechazo.candidatos && estado.documento) {
                estado.documento = Object.assign({}, estado.documento, {candidatos: rechazo.candidatos});
                ponerCandidatos(estado.documento);
                alCambiarElDestino(estado.documento);
            }
            const sueltos = fp.pintarErrores(formulario, rechazo.errores);
            caja(mensaje, rechazo.texto, 'error', rechazo.detalle.concat(sueltos));
            if (!Object.keys(rechazo.errores).length) enfocar(mensaje);
        }

        formDestino.addEventListener('submit', function (evento) {
            evento.preventDefault();
            const d = estado.documento;
            if (!d) return;
            const valores = {destino: destinoElegido(), auxiliar_id: (campo(formDestino, 'auxiliar_id') || {}).value,
                confirmar_coincidencia: !!(campo(formDestino, 'confirmar_coincidencia') || {}).checked,
                nota: (campo(formDestino, 'nota') || {}).value};
            fp.ocupado(formDestino, async function () {
                caja(mensajeDestino, '');
                const r = await fp.enviar(ruta('destino', d.id), datosDelDestino(valores, d), {clavero: claveroDestino});
                if (r.ok) {
                    fp.quitarErrores(formDestino);
                    cerrarElDocumento();
                    fp.avisar(textoDelDestino(r.datos, d), 'exito');
                    await leerDocumentos();
                    return;
                }
                alRechazarDelDocumento(r, formDestino, mensajeDestino);
            });
        });

        formAnular.addEventListener('submit', function (evento) {
            evento.preventDefault();
            const d = estado.documento;
            if (!d || !d.destino) return;
            const motivo = (campo(formAnular, 'motivo') || {}).value;
            fp.ocupado(formAnular, async function () {
                caja(mensajeAnular, '');
                const r = await fp.enviar(ruta('anular', d.destino.id), {motivo: motivo === undefined ? '' : motivo},
                    {clavero: claveroAnular});
                if (r.ok) {
                    fp.quitarErrores(formAnular);
                    cerrarElDocumento();
                    fp.avisar(poner(TEXTOS.anulado, {documento: nombreDelComprobante(d).trim()}), 'exito',
                        {detalle: (r.datos.avisos || []).map(function (a) { return a.texto; }).filter(Boolean)});
                    await leerDocumentos();
                    return;
                }
                alRechazarDelDocumento(r, formAnular, mensajeAnular);
            });
        });

        docFiltro.addEventListener('submit', function (evento) {
            evento.preventDefault();
            fp.ocupado(docFiltro, function () {
                estado.filtro = (campo(docFiltro, 'estado') || {}).value || 'pendiente';
                estado.pagina = 1;
                cerrarElDocumento();
                return leerDocumentos();
            });
        });
        docAnterior.addEventListener('click', function () {
            const p = paginas((estado.lista || {}).paginacion);
            if (p.anterior === null) return;
            estado.pagina = p.anterior;
            leerDocumentos();
        });
        docSiguiente.addEventListener('click', function () {
            const p = paginas((estado.lista || {}).paginacion);
            if (p.siguiente === null) return;
            estado.pagina = p.siguiente;
            leerDocumentos();
        });

        // ------------------------------------------------------------ arranque

        const filtro = campo(docFiltro, 'estado');
        if (filtro) filtro.value = estado.filtro;
        pintarEstadoDeDocumentos();
        leerCobertura(estado.anio);
        leerDocumentos();
    }

    return {
        RUTAS: RUTAS, AMBITOS: AMBITOS, AMBITOS_DE_LA_APERTURA: AMBITOS_DE_LA_APERTURA, ESTADOS: ESTADOS,
        DECLARABLES: DECLARABLES, FUENTES: FUENTES, DE_ASIENTOS: DE_ASIENTOS, HECHOS: HECHOS, CONTRADICEN: CONTRADICEN,
        DESTINOS: DESTINOS, FILTROS: FILTROS, COMPROBANTES: COMPROBANTES, CLASIFICACIONES: CLASIFICACIONES,
        PERMISOS: PERMISOS, URL_SUSCRIPCION: URL_SUSCRIPCION, URL_DOCUMENTO: URL_DOCUMENTO, TEXTOS: TEXTOS,
        ruta: ruta, resumenDelInicio: resumenDelInicio, textoDeLaGuarda: textoDeLaGuarda,
        puedeCambiarLaGuarda: puedeCambiarLaGuarda, datosDeLaGuarda: datosDeLaGuarda,
        textoDelCambioDeLaGuarda: textoDelCambioDeLaGuarda, ambitosDeLaApertura: ambitosDeLaApertura,
        textoDeContradiccion: textoDeContradiccion, contradiccionesPara: contradiccionesPara, celda: celda,
        filasDeMeses: filasDeMeses, opcionesDeEstado: opcionesDeEstado, hechosDelMes: hechosDelMes,
        detalleDelMes: detalleDelMes, datosDeLaDeclaracion: datosDeLaDeclaracion, erroresDelFormulario: erroresDelFormulario,
        rechazoDeLaDeclaracion: rechazoDeLaDeclaracion, conMes: conMes, textoSinCobertura: textoSinCobertura, anios: anios,
        estadoDeDocumentos: estadoDeDocumentos, estadoDelRechazo: estadoDelRechazo, consultaDeDocumentos: consultaDeDocumentos,
        filaDeDocumento: filaDeDocumento, destinosPosibles: destinosPosibles, textoDelCandidato: textoDelCandidato,
        pideCoincidencia: pideCoincidencia, datosDelDestino: datosDelDestino, rechazoDelDocumento: rechazoDelDocumento,
        textoDelDestino: textoDelDestino, resumenDeLaLista: resumenDeLaLista, paginas: paginas, consultaDesde: consultaDesde, busquedaDe: busquedaDe,
        pantalla: pantalla
    };
}));
