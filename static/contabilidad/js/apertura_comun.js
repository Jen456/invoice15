/* Lógica sin DOM del asistente de «Apertura contable» (recorrido contable, paquete U2): las rutas de la API que consume,
   los pasos del asistente y cuál se abre, los textos de los valores del modelo, el cuerpo de cada envío (crear, cambiar
   el encabezado, captura directa, mapear desde un lote con las decisiones por fila, confirmar con su respaldo o con la
   excepción), la traducción de los errores de una decisión a su fila, lo que se revisa de la captura y de las cuentas
   escritas antes de enviar, la revisión de un archivo antes de subirlo, qué archivo de saldos se puede volver a abrir, lo
   que dice la apertura de su respaldo y qué enlaces de «Lo que sigue» se ofrecen. La usa apertura.js
   (`window.FpApertura`); con Node la prueba tests/frontend/apertura.test.cjs.

   Aquí no hay ninguna regla contable: las decide el servidor (core/contabilidad/apertura.py, apertura_importar.py,
   inicio_contable.py y respaldo_exigido.py; contrato C6-A §6). Lo que se calcula aquí es presentación o la forma del
   envío; ante la duda, se envía y el servidor responde. Los importes escritos viajan tal como se escribieron (el servidor
   admite «1.234,56», «1,234.56» y «1234,56» y responde por campo lo que no lee); vacío = null (desconocido, nunca cero). */
(function (global, fabrica) {
    'use strict';
    const modulo = fabrica();
    if (typeof module === 'object' && module && module.exports) {
        module.exports = modulo;
        return;
    }
    global.FpApertura = modulo;
}(typeof window !== 'undefined' ? window : globalThis, function () {
    'use strict';

    // Rutas de la API (bajo /contabilidad/api/) del corte 1 de la apertura (C6-A §6.3) y la lista de cuentas (C2). Las
    // comprueba tests/test_pagina_apertura.py contra las URL del servidor.
    const RUTAS = {
        apertura: 'apertura/',
        detalle: 'apertura/{id}/',
        lineas: 'apertura/{id}/lineas/',
        importar: 'apertura/{id}/importar/',
        lote: 'apertura/importar/{id}/',
        mapear: 'apertura/{id}/mapear/',
        respaldos: 'apertura/{id}/respaldos/',
        respaldo_anular: 'apertura/respaldos/{id}/anular/',
        respaldo_descargar: 'apertura/respaldos/{id}/descargar/',
        descartar: 'apertura/{id}/descartar/',
        validar: 'apertura/{id}/validar/',
        enviar: 'apertura/{id}/enviar/',
        devolver: 'apertura/{id}/devolver/',
        confirmar: 'apertura/{id}/confirmar/',
        cuentas: 'cuentas/'
    };

    // Los pasos del asistente, en orden (el código va en `?paso=` y en `detail.paso` de `fp-apertura:estado`).
    const PASOS = ['elegir', 'saldos', 'auxiliares', 'revisar', 'resultado'];
    const NOMBRES_DE_PASO = {elegir: '1 · Elegir inicio', saldos: '2 · Corte y saldos', auxiliares: '3 · Detalle de los saldos',
        revisar: '4 · Revisar y confirmar', resultado: '5 · Asiento inicial'};

    // Los valores del modelo (core/contabilidad/modelos_apertura.py) con su texto. La API no los publica: los vigila
    // tests/test_pagina_apertura.py contra el modelo.
    const MODALIDADES = [['saldos', 'Saldos de apertura (estados financieros)'], ['historial', 'Reconstrucción histórica']];
    const FUENTES = [['balance_comprobacion', 'Balance de comprobación'], ['estado_situacion', 'Estado de situación'],
        ['captura_manual', 'Captura manual'], ['sistema_anterior', 'Sistema anterior'],
        ['inicio_actividades', 'Inicio de actividades']];
    const ESTADOS = {borrador: 'Borrador', en_revision: 'En revisión', confirmada: 'Confirmada', sustituida: 'Sustituida',
        reversada: 'Reversada', descartada: 'Descartada'};
    const RESULTADOS = [['', 'Sin declarar'], ['no_aplica', 'No aplica'], ['en_cuentas_nominales', 'En cuentas de resultados'],
        ['en_patrimonio', 'En patrimonio']];
    const MODOS_INVENTARIO = [['solo_conciliar', 'Solo conciliar con el kardex'], ['reiniciar_kardex', 'Reiniciar el kardex']];
    // Ámbitos que se pueden declarar «no aplica» (cobertura.AMBITOS_DECLARABLES), con su nombre.
    const AMBITOS = [['clientes', 'Clientes'], ['proveedores', 'Proveedores'], ['inventario', 'Inventario'], ['bancos', 'Bancos'],
        ['activos', 'Activos fijos'], ['tributario', 'Saldos tributarios']];
    // Estados de una fila del lote (apertura_importar) y de los auxiliares de una línea (apertura.estado_auxiliares).
    const ESTADOS_DE_FILA = {valida: 'Lista', sin_cuenta: 'Sin cuenta', de_grupo: 'Cuenta de grupo', duplicada: 'Repetida',
        omitida: 'Omitida', error: 'Con error'};
    const ESTADOS_DE_DETALLE = {sin_declarar: 'Sin detalle declarado', sin_detalle: 'Falta el detalle', incompleto: 'Detalle incompleto',
        conciliada: 'Detalle completo', no_concilia: 'El detalle no cuadra'};
    const DETALLES = {cliente: 'Clientes', proveedor: 'Proveedores', inventario: 'Inventario', banco: 'Bancos', activo: 'Activos fijos',
        tributario: 'Tributario', '': '—'};
    const ESTADOS_DE_COBERTURA = {pendiente: 'Pendiente', parcial: 'Parcial', conciliada: 'Conciliada', no_aplica: 'No aplica'};
    const NOMBRES_DE_REPORTE = {estado_situacion: 'Estado de situación posterior al corte', f104_f103_ats: '104, 103 y ATS',
        resultado_anual_101: 'Resultado anual y 101'};
    const ACCIONES_DEL_HISTORIAL = {creada: 'Creada', modificada: 'Encabezado cambiado', importada: 'Archivo de saldos subido',
        mapeada: 'Líneas guardadas', respaldo_subido: 'Respaldo subido', respaldo_anulado: 'Respaldo anulado',
        enviada_revision: 'Enviada a revisión', devuelta: 'Devuelta a borrador', confirmada: 'Confirmada', descartada: 'Descartada'};
    // `data-state` de la etiqueta compartida `.fp-work-tag` (static/css/facturaporaqui.css) para cada estado.
    const TONO = {borrador: 'pendiente', en_revision: 'revisar', confirmada: 'completada', descartada: 'descartada',
        pendiente: 'pendiente', parcial: 'revisar', conciliada: 'completada', no_aplica: 'descartada', valida: 'completada',
        omitida: 'descartada', error: 'revisar', sin_cuenta: 'revisar', de_grupo: 'revisar', duplicada: 'revisar',
        vigente: 'completada', anulado: 'descartada'};
    // Bloqueos que se resuelven en el plan de cuentas (clase, tipo o estado de la cuenta).
    const BLOQUEOS_DEL_PLAN = ['cuenta_de_grupo', 'cuenta_inactiva', 'cuenta_sin_clase', 'cuenta_no_aplica'];
    const MOTIVO_EXCEPCION_MIN = 20, MOTIVO_EXCEPCION_MAX = 500;   // respaldo_exigido.MOTIVO_MIN / MOTIVO_MAX
    const MB = 1024 * 1024;
    const TEXTO_CUENTA_FUERA = 'Elige una cuenta de movimiento de la lista (código · nombre).';
    const TEXTO_FILA_VACIA = 'Fila vacía: escribe la cuenta o quítala.';

    function ruta(nombre, id) {
        const plantilla = RUTAS[nombre];
        if (!plantilla) throw new Error('Ruta desconocida: ' + nombre);
        if (plantilla.indexOf('{id}') === -1) return plantilla;
        if (id === null || id === undefined || id === '') throw new Error('La ruta ' + nombre + ' necesita un id');
        return plantilla.replace('{id}', encodeURIComponent(id));
    }

    function texto(pares, valor) {
        const par = pares.find(function (p) { return p[0] === valor; });
        return par ? par[1] : (valor || '');
    }

    function limpio(valor) {
        return String(valor === null || valor === undefined ? '' : valor).split(/\s+/).filter(Boolean).join(' ');
    }

    function plural(n, uno, varios) {
        return n + ' ' + (n === 1 ? uno : varios);
    }

    // ---------------------------------------------------------------- fechas (AAAA-MM-DD, sin zona horaria)

    function desplazar(fecha, dias) {
        const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(fecha || ''));
        if (!m) return null;
        const t = new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3])) + dias * 86400000);
        if (isNaN(t.getTime())) return null;
        return t.getUTCFullYear() + '-' + String(t.getUTCMonth() + 1).padStart(2, '0') + '-' + String(t.getUTCDate()).padStart(2, '0');
    }

    /* El primer día de las operaciones nuevas, como lo calcula el servidor (C6-A §6.5, regla 1): en saldos, el día
       siguiente al corte; en historial, el siguiente al último día del historial. Solo para mostrarlo mientras se escribe:
       el que vale es `configuracion.operaciones_desde`. */
    function operacionesDesde(modalidad, valores) {
        if (modalidad === 'historial') return desplazar(valores.historial_hasta, 1);
        return desplazar(valores.fecha_corte, 1);
    }

    /* En historial, el corte de la apertura es el día anterior al inicio del historial (el saldo anterior al rango). */
    function corteDelHistorial(desde) {
        return desplazar(desde, -1);
    }

    // ---------------------------------------------------------------- pasos

    /* Qué pasos se pueden abrir con lo que respondió GET apertura/ (`datos`): elegir, siempre; saldos, detalle y revisar,
       con una apertura (en preparación o, para consultarla, la confirmada); el asiento inicial, con la confirmada. */
    function pasosDisponibles(datos) {
        const apertura = datos && datos.apertura;
        const vigente = datos && datos.vigente;
        return {elegir: true, saldos: !!apertura, auxiliares: !!apertura, revisar: !!apertura, resultado: !!vigente};
    }

    /* El paso que se abre: el pedido (`?paso=`) si se puede abrir; si no, el que toca según el estado de la apertura. */
    function pasoInicial(datos, pedido) {
        const disponibles = pasosDisponibles(datos);
        if (pedido && disponibles[pedido]) return pedido;
        const apertura = datos && datos.apertura;
        if (!apertura) return 'elegir';
        if (apertura.estado === 'confirmada') return 'resultado';
        if (apertura.estado === 'en_revision') return 'revisar';
        if (apertura.sin_saldos) return 'revisar';
        return 'saldos';
    }

    // ---------------------------------------------------------------- permisos y capacidades

    /* Lo que se puede hacer en la pantalla: la acción del rol (`fp.pagina.funciones.apertura.acciones`, ya falsa con el
       plan vencido) y la capacidad del recurso (`capacidades` de GET apertura/: permiso ∧ estado ∧ licencia). Las dos. */
    function acciones(funcion, capacidades) {
        const delRol = (funcion && funcion.acciones) || {};
        const delRecurso = capacidades || {};
        const preparar = !!delRol.preparar, confirmar = !!delRol.confirmar;
        return {
            crear: preparar,
            editar: preparar && !!delRecurso.editar,
            importar: preparar && !!delRecurso.editar,
            mapear: preparar && !!delRecurso.editar,
            respaldar: preparar && !!delRecurso.validar,   // subir y anular respaldos: borrador o en revisión
            validar: preparar && !!delRecurso.validar,
            enviar: preparar && !!delRecurso.enviar,
            descartar: preparar && !!delRecurso.descartar,
            devolver: confirmar && !!delRecurso.devolver,
            confirmar: confirmar && !!delRecurso.confirmar
        };
    }

    // ---------------------------------------------------------------- envíos

    /* El cuerpo de POST apertura/ (crear la configuración y el borrador) con lo escrito en el formulario. Solo lleva lo de
       su modalidad; `sin_saldos` solo con la fuente «inicio de actividades». */
    function cuerpoDeCrear(valores) {
        const modalidad = valores.modalidad || '';
        const cuerpo = {modalidad: modalidad, fuente: valores.fuente || '', fuente_detalle: limpio(valores.fuente_detalle)};
        if (modalidad === 'historial') {
            cuerpo.historial_desde = valores.historial_desde || '';
            cuerpo.historial_hasta = valores.historial_hasta || '';
        } else {
            cuerpo.fecha_corte = valores.fecha_corte || '';
        }
        if (cuerpo.fuente === 'inicio_actividades' && valores.sin_saldos) cuerpo.sin_saldos = true;
        return cuerpo;
    }

    function importeEnviado(valor) {
        const escrito = String(valor === null || valor === undefined ? '' : valor).trim();
        return escrito ? escrito : null;
    }

    function mismoImporte(a, b) {
        if ((a === null || a === undefined || a === '') && (b === null || b === undefined || b === '')) return true;
        return String(a) === String(b);
    }

    /* El cuerpo de PATCH apertura/<id>/ (sin `version`): solo lo que cambió frente a la apertura y la configuración que se
       leyeron. `valores.ambitos` = `[{ambito, nota}]` de los marcados. Vacío si no cambió nada (entonces no se envía). */
    function cambiosDelEncabezado(apertura, configuracion, valores) {
        const cambios = {};
        const modalidad = configuracion ? configuracion.modalidad : 'saldos';
        if (modalidad === 'historial') {
            if ('historial_hasta' in valores && valores.historial_hasta !== (configuracion.historial_hasta || '')) {
                cambios.historial_hasta = valores.historial_hasta;
            }
        } else if ('fecha_corte' in valores && valores.fecha_corte !== (apertura.fecha_corte || '')) {
            cambios.fecha_corte = valores.fecha_corte;
        }
        if ('fuente' in valores && valores.fuente !== apertura.fuente) cambios.fuente = valores.fuente;
        if ('fuente_detalle' in valores && limpio(valores.fuente_detalle) !== (apertura.fuente_detalle || '')) {
            cambios.fuente_detalle = limpio(valores.fuente_detalle);
        }
        if ('resultado_ejercicio' in valores && valores.resultado_ejercicio !== (apertura.resultado_ejercicio || '')) {
            cambios.resultado_ejercicio = valores.resultado_ejercicio;
        }
        if ('resultado_acumulado' in valores && !mismoImporte(importeEnviado(valores.resultado_acumulado), apertura.resultado_acumulado)) {
            cambios.resultado_acumulado = importeEnviado(valores.resultado_acumulado);
        }
        if ('inventario_modo' in valores && valores.inventario_modo !== apertura.inventario_modo) {
            cambios.inventario_modo = valores.inventario_modo;
        }
        if ('ambitos' in valores) {
            const antes = (apertura.ambitos_no_aplican || []).map(function (a) { return a.ambito + '\u0000' + limpio(a.nota); });
            const ahora = valores.ambitos.map(function (a) { return {ambito: a.ambito, nota: limpio(a.nota)}; });
            if (JSON.stringify(antes) !== JSON.stringify(ahora.map(function (a) { return a.ambito + '\u0000' + a.nota; }))) {
                cambios.ambitos_no_aplican = ahora;
            }
        }
        return cambios;
    }

    /* Una fila de la captura sin cuenta, rubro, debe ni haber (la que se añadió y nadie llenó): no se envía como una línea
       sin cuenta y con el importe pendiente; se marca para escribirla o quitarla (REV-U2-5). */
    function filaVacia(fila) {
        return !limpio(fila.cuenta_texto) && !limpio(fila.rubro) && !limpio(fila.debe) && !limpio(fila.haber);
    }

    /* Lo que se revisa de la captura antes de enviarla (el servidor lo vuelve a revisar todo), con los errores en la
       posición de la tabla (`lineas.<i>.cuenta_id`, la misma que traen los errores de mapear): cada fila con su `cuenta_id`
       resuelto de lo escrito (`cuenta_texto`), las filas vacías y las cuentas que no son de la lista `elegibles`.
       `desconocidas`: cuántas cuentas escritas no están en la lista (quien envía vuelve a leerla una vez: pudo crearse o
       activarse en otra pestaña, REV-U2-6). */
    function revisarCaptura(filas, elegibles) {
        const errores = {};
        let desconocidas = 0;
        const resueltas = (filas || []).map(function (fila, i) {
            if (filaVacia(fila)) {
                errores['lineas.' + i + '.cuenta_id'] = [TEXTO_FILA_VACIA];
                return Object.assign({}, fila, {cuenta_id: null});
            }
            const id = resolverCuenta(fila.cuenta_texto, elegibles);
            if (id === null) {
                errores['lineas.' + i + '.cuenta_id'] = [TEXTO_CUENTA_FUERA];
                desconocidas++;
            }
            return Object.assign({}, fila, {cuenta_id: id || null});
        });
        return {filas: resueltas, errores: errores, desconocidas: desconocidas};
    }

    /* La cuenta escrita en las filas de un lote (`decisiones`: `{fila: {cuenta_texto?, …}}`, lo decidido en la pantalla):
       `ids` = `{fila: id | null}` de las filas con algo escrito, los errores `filas.<n>.cuenta_id` de las que no son de la
       lista `elegibles` y cuántas son (`desconocidas`, como en revisarCaptura). */
    function cuentasDeLasDecisiones(decisiones, elegibles) {
        const ids = {}, errores = {};
        let desconocidas = 0;
        Object.keys(decisiones || {}).forEach(function (fila) {
            const d = decisiones[fila] || {};
            if (d.cuenta_texto === undefined) return;
            const id = resolverCuenta(d.cuenta_texto, elegibles);
            if (id === null) {
                errores['filas.' + fila + '.cuenta_id'] = [TEXTO_CUENTA_FUERA];
                desconocidas++;
            }
            ids[fila] = id || null;
        });
        return {ids: ids, errores: errores, desconocidas: desconocidas};
    }

    /* `lineas` de la captura directa de mapear (el conjunto completo) con las filas del formulario
       `[{cuenta_id, rubro, debe, haber, es_resultado_ejercicio}]`: los importes tal como se escribieron (vacío = null). */
    function lineasDeCaptura(filas) {
        return filas.map(function (fila) {
            const linea = {cuenta_id: fila.cuenta_id === '' || fila.cuenta_id === undefined ? null : fila.cuenta_id,
                rubro: limpio(fila.rubro), debe: importeEnviado(fila.debe), haber: importeEnviado(fila.haber)};
            if (fila.es_resultado_ejercicio) linea.es_resultado_ejercicio = true;
            return linea;
        });
    }

    /* Las decisiones por fila de un lote que se envían a mapear, ordenadas por fila, y `posiciones` (posición en la lista
       enviada → número de fila) para llevar a su fila los errores `decisiones.<i>.<campo>`. `locales`: `{fila: {cuenta_id?,
       omitir?, motivo?, agrupar?, es_resultado_ejercicio?}}` (lo que la persona cambió en la pantalla: vive aquí hasta que
       mapear termina bien). Una fila sin nada decidido no se envía. */
    function decisionesDelLote(locales) {
        const filas = Object.keys(locales || {}).map(Number).filter(function (n) { return isFinite(n); }).sort(function (a, b) { return a - b; });
        const decisiones = [], posiciones = [];
        filas.forEach(function (fila) {
            const d = locales[fila] || {};
            const decision = {fila: fila};
            if (d.omitir) {
                decision.omitir = true;
                decision.motivo = limpio(d.motivo);
            } else {
                if (d.cuenta_id !== null && d.cuenta_id !== undefined && d.cuenta_id !== '') decision.cuenta_id = d.cuenta_id;
                if (d.agrupar) decision.agrupar = true;
                if (d.es_resultado_ejercicio) decision.es_resultado_ejercicio = true;
            }
            if (Object.keys(decision).length === 1) return;
            posiciones.push(fila);
            decisiones.push(decision);
        });
        return {decisiones: decisiones, posiciones: posiciones};
    }

    /* Los errores de mapear desde un lote, con cada uno en su fila: `decisiones.<i>.<campo>` → `filas.<n>.<campo>` (la
       posición de la decisión enviada es otra cosa que el número de la fila) y `filas.<n>` (la fila entera: celdas de
       más) → `filas.<n>.fila`. Lo demás (`columnas…`, `lineas`) queda igual. */
    function erroresDelLote(errores, posiciones) {
        const resultado = {};
        Object.keys(errores || {}).forEach(function (clave) {
            const textos = errores[clave];
            let destino = clave;
            const decision = /^decisiones\.(\d+)(?:\.(\w+))?$/.exec(clave);
            const fila = /^filas\.(\d+)$/.exec(clave);
            if (decision && posiciones && posiciones[Number(decision[1])] !== undefined) {
                destino = 'filas.' + posiciones[Number(decision[1])] + '.' + (decision[2] || 'fila');
            } else if (fila) {
                destino = 'filas.' + fila[1] + '.fila';
            }
            resultado[destino] = (resultado[destino] || []).concat(textos);
        });
        return resultado;
    }

    /* `{fila: [textos]}` de los errores de fila que ya están en `filas.<n>.<campo>` (para saber qué filas mostrar). */
    function filasConError(errores) {
        const filas = {};
        Object.keys(errores || {}).forEach(function (clave) {
            const m = /^filas\.(\d+)\./.exec(clave);
            if (m) filas[m[1]] = (filas[m[1]] || []).concat(errores[clave]);
        });
        return filas;
    }

    /* Las columnas elegidas, si son otras que las del lote (solo entonces van en el envío): `{codigo, rubro, debe, haber,
       saldo}` con '' → null. */
    function columnasCambiadas(lote, elegidas) {
        const actuales = (lote && lote.columnas) || {};
        const nuevas = {};
        let cambio = false;
        ['codigo', 'rubro', 'debe', 'haber', 'saldo'].forEach(function (campo) {
            const valor = elegidas[campo] ? elegidas[campo] : null;
            nuevas[campo] = valor;
            if (valor !== (actuales[campo] || null)) cambio = true;
        });
        return cambio ? nuevas : null;
    }

    /* Una fila del lote tiene algo que corregir: no está lista, o tiene errores. */
    function filaPorCorregir(fila) {
        return fila.estado !== 'valida' || (fila.errores || []).length > 0;
    }

    // ---------------------------------------------------------------- cuentas

    function etiquetaDeCuenta(cuenta) {
        return cuenta ? cuenta.codigo + ' · ' + cuenta.nombre : '';
    }

    /* Las cuentas que admiten una línea: de movimiento y activas (el servidor lo vuelve a comprobar). */
    function cuentasElegibles(cuentas) {
        return (cuentas || []).filter(function (c) { return c.tipo === 'movimiento' && c.activa; });
    }

    /* Lo escrito en el campo de cuenta → su id: la etiqueta «código · nombre» de la lista, o el código solo. '' si está
       vacío; null si no es ninguna cuenta de la lista. */
    function resolverCuenta(escrito, cuentas) {
        const valor = limpio(escrito);
        if (!valor) return '';
        const lista = cuentas || [];
        const exacta = lista.find(function (c) { return etiquetaDeCuenta(c) === valor; })
            || lista.find(function (c) { return c.codigo === valor; })
            || lista.find(function (c) { return c.codigo === valor.split(' · ')[0]; });
        return exacta ? exacta.id : null;
    }

    // ---------------------------------------------------------------- líneas, respaldo y confirmación

    function vigentes(lineas) {
        return (lineas || []).filter(function (linea) { return !linea.retirada; });
    }

    function respaldosVigentes(archivos) {
        return (archivos || []).filter(function (a) { return a.clase === 'respaldo' && a.estado === 'vigente'; });
    }

    /* Los archivos de saldos importados (`archivos[]` de GET apertura/<id>/, del más reciente al más antiguo). Los lotes de
       auxiliares (`tipo: 'auxiliares'`, P1 y U4) detallan los saldos: no se llevan a la apertura ni se listan como archivo
       de saldos (REV-U2-1). */
    function lotesDeSaldos(archivos) {
        return (archivos || []).filter(function (a) { return a.clase === 'importacion' && a.tipo === 'saldos'; });
    }

    /* El archivo de saldos que se puede volver a revisar y llevar: el más reciente, y solo si sigue en vista previa. Uno
       anterior no se ofrece: el lote se lleva como conjunto completo y sustituiría las líneas que ya se llevaron o se
       escribieron después (REV-U2-4). null si no hay ninguno. */
    function lotePendiente(archivos) {
        const ultimo = lotesDeSaldos(archivos).reduce(function (elegido, a) {
            if (!elegido) return a;
            const fecha = String(a.subido_en || ''), otra = String(elegido.subido_en || '');
            return fecha > otra || (fecha === otra && a.id > elegido.id) ? a : elegido;
        }, null);
        return ultimo && ultimo.estado === 'vista_previa' ? ultimo : null;
    }

    /* La apertura necesita la excepción expresa para confirmarse (respuesta 3 de la propietaria; C6-A §6.10): lleva saldos
       y no tiene ningún respaldo vigente (el archivo de saldos importado no cuenta). */
    function necesitaExcepcion(apertura, archivos) {
        return !!apertura && !apertura.sin_saldos && respaldosVigentes(archivos).length === 0;
    }

    /* Ids de las líneas que confirmar pide aceptar una por una (advertencias `auxiliar_incompleto` de validar). */
    function incompletas(advertencias) {
        const ids = [];
        (advertencias || []).forEach(function (a) {
            if (a.codigo === 'auxiliar_incompleto' && a.linea_id !== undefined && ids.indexOf(a.linea_id) === -1) ids.push(a.linea_id);
        });
        return ids;
    }

    /* El cuerpo de POST apertura/<id>/confirmar/ (sin `version` ni `clave`, que pone quien envía). La excepción solo va
       marcada si se marcó; su motivo, solo entonces. */
    function cuerpoDeConfirmar(valores) {
        const cuerpo = {revisado: !!valores.revisado, nota: limpio(valores.nota),
            incompletos_aceptados: (valores.aceptadas || []).map(Number)};
        if (valores.excepcion) {
            cuerpo.excepcion_respaldo = true;
            cuerpo.excepcion_motivo = limpio(valores.motivo);
        }
        return cuerpo;
    }

    /* Lo que falta en el motivo de la excepción antes de enviar (el servidor lo vuelve a revisar): null si está bien. */
    function revisarMotivo(motivo) {
        const largo = limpio(motivo).length;
        if (largo < MOTIVO_EXCEPCION_MIN) return 'Escribe por qué se confirma sin respaldo, con al menos ' + MOTIVO_EXCEPCION_MIN + ' caracteres.';
        if (largo > MOTIVO_EXCEPCION_MAX) return 'El motivo de la excepción admite hasta ' + MOTIVO_EXCEPCION_MAX + ' caracteres.';
        return null;
    }

    /* «Confirmada sin respaldo por {por} el {en}: {motivo}» (C6-A §6.10), o '' si no hubo excepción. */
    function textoDeExcepcion(excepcion, fechaHora) {
        if (!excepcion) return '';
        const cuando = fechaHora ? fechaHora(excepcion.en) : excepcion.en;
        return 'Confirmada sin respaldo por ' + (excepcion.por || 'una persona') + ' el ' + cuando + ': ' + excepcion.motivo;
    }

    /* El diario del asiento inicial: el día del corte (por defecto el diario muestra el mes en curso). */
    function consultaDelDiario(apertura) {
        const corte = apertura && (apertura.asiento ? apertura.asiento.fecha : apertura.fecha_corte);
        return corte ? {desde: corte, hasta: corte} : {};
    }

    /* Un enlace de «Lo que sigue» del asiento inicial (`funcion` = la del contrato de capacidades, `fp.pagina.funciones` o
       `acceso.funciones` de GET apertura/): va como enlace solo si la función está disponible y, si se pide `accion` (la de
       escritura que ofrece el texto, como `registrar` de `asientos_manuales`), si el rol la tiene (REV-U2-7). Si no,
       `{enlace: false, nota}` con lo que se muestra junto al texto. */
    function siguientePaso(funcion, accion) {
        const f = funcion || {};
        if (f.estado !== 'disponible') return {enlace: false, nota: f.texto || 'todavía no disponible.'};
        if (accion && !(f.acciones || {})[accion]) return {enlace: false, nota: 'tu perfil o el plan solo permiten consultarlo.'};
        return {enlace: true, nota: ''};
    }

    // ---------------------------------------------------------------- archivos

    /* Lo que se revisa de un archivo antes de subirlo (el servidor lo vuelve a revisar todo): que haya uno, su extensión y
       su peso frente al límite de la página (`fp.pagina.limites.tabla` o `.respaldo`) y al de nginx (`peticion`, 10 MB:
       por encima respondería un 413 en HTML). Devuelve el texto del problema o null. */
    function revisarArchivo(archivo, limite, peticion) {
        if (!archivo) return 'Elige un archivo.';
        const nombre = String(archivo.name || '').toLowerCase();
        const extensiones = (limite && limite.extensiones) || [];
        if (extensiones.length && !extensiones.some(function (e) { return nombre.endsWith(e); })) {
            return 'Este archivo no es de un tipo admitido: ' + ((limite && limite.texto) || extensiones.join(', '));
        }
        const maximo = Math.min((limite && limite.bytes) || Infinity, (peticion && peticion.bytes) || Infinity);
        if (isFinite(maximo) && archivo.size > maximo) {
            return 'El archivo pesa ' + (Math.round(archivo.size / MB * 10) / 10).toString().replace('.', ',') + ' MB y el máximo es '
                + Math.round(maximo / MB) + ' MB: ' + ((limite && limite.texto) || 'redúcelo e inténtalo de nuevo.');
        }
        if (archivo.size === 0) return 'El archivo está vacío.';
        return null;
    }

    /* Los textos de un archivo rechazado (400 con `errores.archivo` desde P9; 413 de nginx, que no es JSON). */
    function erroresDelArchivo(respuesta) {
        if (respuesta.tipo === 'grande') return {archivo: [respuesta.texto]};
        const errores = Object.assign({}, respuesta.errores || {});
        if (!errores.archivo && ['formato', 'archivo_grande', 'demasiadas_filas'].indexOf(respuesta.codigo) !== -1) {
            errores.archivo = [respuesta.texto];
        }
        return errores;
    }

    /* El enlace que arregla un bloqueo de validar, si lo tiene: los del plan de cuentas van a la cuenta (con una sola
       línea afectada) o al plan. `lineas`: las de la apertura, para leer la cuenta de una línea. */
    function arreglo(bloqueo, lineas) {
        if (BLOQUEOS_DEL_PLAN.indexOf(bloqueo.codigo) === -1) return null;
        const ids = bloqueo.lineas || [];
        const linea = ids.length === 1 ? (lineas || []).find(function (l) { return l.id === ids[0]; }) : null;
        return linea && linea.cuenta ? {pagina: 'cuentas', consulta: {cuenta: linea.cuenta.id}, texto: 'Abrir la cuenta ' + linea.cuenta.codigo}
            : {pagina: 'cuentas', consulta: {}, texto: 'Abrir el plan de cuentas'};
    }

    return {
        RUTAS: RUTAS, PASOS: PASOS, NOMBRES_DE_PASO: NOMBRES_DE_PASO, MODALIDADES: MODALIDADES, FUENTES: FUENTES, ESTADOS: ESTADOS,
        RESULTADOS: RESULTADOS, MODOS_INVENTARIO: MODOS_INVENTARIO, AMBITOS: AMBITOS, ESTADOS_DE_FILA: ESTADOS_DE_FILA,
        ESTADOS_DE_DETALLE: ESTADOS_DE_DETALLE, DETALLES: DETALLES, ESTADOS_DE_COBERTURA: ESTADOS_DE_COBERTURA,
        NOMBRES_DE_REPORTE: NOMBRES_DE_REPORTE, ACCIONES_DEL_HISTORIAL: ACCIONES_DEL_HISTORIAL, TONO: TONO,
        MOTIVO_EXCEPCION_MIN: MOTIVO_EXCEPCION_MIN, MOTIVO_EXCEPCION_MAX: MOTIVO_EXCEPCION_MAX,
        ruta: ruta, texto: texto, limpio: limpio, plural: plural, desplazar: desplazar, operacionesDesde: operacionesDesde,
        corteDelHistorial: corteDelHistorial, pasosDisponibles: pasosDisponibles, pasoInicial: pasoInicial, acciones: acciones,
        cuerpoDeCrear: cuerpoDeCrear, cambiosDelEncabezado: cambiosDelEncabezado, filaVacia: filaVacia,
        revisarCaptura: revisarCaptura, cuentasDeLasDecisiones: cuentasDeLasDecisiones, lineasDeCaptura: lineasDeCaptura,
        decisionesDelLote: decisionesDelLote, erroresDelLote: erroresDelLote, filasConError: filasConError,
        columnasCambiadas: columnasCambiadas, filaPorCorregir: filaPorCorregir, etiquetaDeCuenta: etiquetaDeCuenta,
        cuentasElegibles: cuentasElegibles, resolverCuenta: resolverCuenta, vigentes: vigentes, respaldosVigentes: respaldosVigentes,
        lotesDeSaldos: lotesDeSaldos, lotePendiente: lotePendiente,
        necesitaExcepcion: necesitaExcepcion, incompletas: incompletas, cuerpoDeConfirmar: cuerpoDeConfirmar,
        revisarMotivo: revisarMotivo, textoDeExcepcion: textoDeExcepcion, consultaDelDiario: consultaDelDiario,
        siguientePaso: siguientePaso, revisarArchivo: revisarArchivo, erroresDelArchivo: erroresDelArchivo, arreglo: arreglo
    };
}));
