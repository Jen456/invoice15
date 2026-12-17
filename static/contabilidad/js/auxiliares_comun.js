/* Lógica sin DOM del detalle de los saldos de la apertura (auxiliares) y de lo que el asistente pinta del servidor unido
   (recorrido contable, paquete U4): las rutas de la API que consumen el panel #fpAperturaAuxiliares
   (apertura_auxiliares.js) y el asistente (apertura.js), los textos de los valores del modelo, los campos de la captura
   por naturaleza, el cuerpo de cada envío (agregar a mano, aplicar un lote con sus decisiones por fila, vincular,
   desvincular —también declarando que es otro documento—, completar, partidas de banco, la guarda de la importación), la
   traducción de los errores del servidor a la fila y al campo de la pantalla, el resumen de un lote (también uno ya
   aplicado) y el detalle nuevo de validar y de la historia (productos del inventario, cuentas de control, el auxiliar que
   la cuenta declara hoy, el kardex de la confirmación). Con Node la prueba tests/frontend/auxiliares.test.cjs.

   Aquí no hay ninguna regla contable: las decide el servidor (core/contabilidad/auxiliares.py, auxiliares_importar.py,
   inventario_inicial.py, cobertura.py, cuentas.py, historico.py; contrato C6-A §6 y la lista única
   entregas/facturaporaqui/INTERFAZ-PENDIENTE-CONTABLE.md, entradas 5 y 6). Lo que se calcula aquí es presentación o la
   forma del envío. Los importes escritos viajan tal como se escribieron (el servidor admite «1.234,56», «1,234.56» y
   «1234,56» y responde por campo lo que no lee); vacío = no se envía (desconocido, nunca cero). */
(function (global, fabrica) {
    'use strict';
    const modulo = fabrica();
    if (typeof module === 'object' && module && module.exports) {
        module.exports = modulo;
        return;
    }
    global.FpAuxiliares = modulo;
}(typeof window !== 'undefined' ? window : globalThis, function () {
    'use strict';

    // Rutas de la API (bajo /contabilidad/api/). Las comprueba tests/test_pagina_auxiliares.py contra las URL del servidor.
    const RUTAS = {
        auxiliares: 'apertura/{id}/auxiliares/',            // GET la lista; POST agregar (a mano o desde un lote)
        anular: 'apertura/auxiliares/{id}/anular/',
        vincular: 'apertura/auxiliares/{id}/vincular/',
        desvincular: 'apertura/auxiliares/{id}/desvincular/',
        completar: 'apertura/auxiliares/{id}/completar/',
        partidas: 'apertura/auxiliares/{id}/partidas/',
        partida_anular: 'apertura/partidas/{id}/anular/',
        importar: 'apertura/{id}/importar/',                 // con tipo=auxiliares y linea_id
        lote: 'apertura/importar/{id}/',
        productos: 'kardex/productos/',
        guarda: 'apertura/guarda-importacion/'
    };

    // Los valores del modelo (core/contabilidad/modelos_apertura.py) con su texto; los vigila tests/test_pagina_auxiliares.py.
    const NATURALEZAS = [['cliente', 'Clientes'], ['proveedor', 'Proveedores'], ['inventario', 'Inventario'], ['banco', 'Bancos'],
        ['activo', 'Activos'], ['tributario', 'Tributario']];
    const DE_TERCERO = ['cliente', 'proveedor'];
    const IMPORTABLES = ['cliente', 'proveedor', 'inventario'];   // auxiliares_importar.IMPORTABLES
    const CONCEPTOS = [['credito_iva_adquisiciones', 'Crédito tributario de IVA por adquisiciones'],
        ['credito_iva_retenciones', 'Crédito tributario de IVA por retenciones'],
        ['retenciones_renta_por_compensar', 'Retenciones de renta por compensar'], ['iva_por_pagar', 'IVA por pagar'],
        ['retenciones_por_pagar', 'Retenciones por pagar'], ['otro', 'Otro']];
    const TIPOS_PARTIDA = [['deposito_transito', 'Depósito en tránsito'], ['cheque_pendiente', 'Cheque pendiente de cobro'],
        ['otra', 'Otra']];
    const SENTIDOS = [['ingreso', 'Ingreso'], ['egreso', 'Egreso']];
    const TIPOS_IDENTIFICACION = [['', 'Según sus cifras'], ['04', 'RUC'], ['05', 'Cédula'], ['06', 'Pasaporte'],
        ['07', 'Consumidor final'], ['08', 'Exterior']];
    // Campos que `completar` llena si están vacíos (auxiliares.COMPLETABLES), con su texto y su tipo de control.
    const COMPLETABLES = [['documento_fecha', 'Fecha del documento', 'date'], ['vencimiento', 'Vencimiento', 'date'],
        ['clave_acceso', 'Clave de acceso (49 cifras)', 'text'], ['documento_total', 'Total del documento', 'importe']];
    const MODOS = [['agregar', 'Agregar al detalle que ya tiene'], ['reemplazar', 'Reemplazar el detalle de la línea']];
    const ESTADOS_LISTA = [['vigente', 'Vigentes'], ['anulado', 'Anulados'], ['todos', 'Todos']];
    const ESTADOS_DE_CONCILIACION = {sin_declarar: 'Sin detalle declarado', sin_detalle: 'Falta el detalle',
        incompleto: 'Detalle incompleto', conciliada: 'Detalle completo', no_concilia: 'El detalle no cuadra',
        importe_pendiente: 'Importe pendiente'};
    const ESTADOS_DE_VINCULO = {vigente: 'Vinculado', no_concilia: 'Vinculado, con otro saldo al corte', roto: 'Vínculo roto'};
    const ESTADOS_DE_FILA = {valida: 'Lista', error: 'Con error', omitida: 'Omitida'};
    // `data-state` de la etiqueta compartida `.fp-work-tag` (static/css/facturaporaqui.css).
    const TONO = {conciliada: 'completada', sin_detalle: 'pendiente', incompleto: 'revisar', no_concilia: 'revisar',
        sin_declarar: 'descartada', importe_pendiente: 'pendiente', vigente: 'completada', anulado: 'descartada',
        roto: 'revisar', valida: 'completada', error: 'revisar', omitida: 'descartada', vista_previa: 'pendiente',
        aplicado: 'completada', pendiente: 'pendiente', anulada: 'descartada', sin_extracto: 'pendiente'};
    const TEXTO_NOTA_DISTINTO = 'Escribe en la nota por qué este documento es distinto del que ya tiene la aplicación.';
    const TEXTO_PRODUCTO_FUERA = 'Elige el producto de la lista (código · nombre).';
    const MB = 1024 * 1024;

    // Campos de la captura a mano por naturaleza: `[nombre en la pantalla, clave del envío (con su bloque), texto, tipo]`.
    // El nombre lleva `_` en vez de `.` (los errores `auxiliares.<n>.tercero.identificacion` se llevan a
    // `auxiliares.<n>.tercero_identificacion`, que fp.pintarErrores encuentra en la fila).
    const CAMPOS = {
        cartera: [['tercero_identificacion', 'tercero.identificacion', 'Identificación', 'text', true],
            ['tercero_nombre', 'tercero.nombre', 'Nombre o razón social', 'text', true],
            ['tercero_tipo_identificacion', 'tercero.tipo_identificacion', 'Tipo de identificación', 'tipo_identificacion'],
            ['documento_numero', 'documento.numero', 'Número del documento', 'text'],
            ['documento_fecha', 'documento.fecha', 'Fecha', 'date'],
            ['documento_vencimiento', 'documento.vencimiento', 'Vencimiento', 'date'],
            ['saldo_inicial', 'saldo_inicial', 'Saldo al corte', 'importe', true],
            ['documento_total', 'documento.total', 'Total del documento', 'importe']],
        inventario: [['inventario_producto', 'inventario.producto_id', 'Producto', 'producto', true],
            ['inventario_almacen', 'inventario.almacen', 'Almacén', 'text'],
            ['inventario_cantidad', 'inventario.cantidad', 'Cantidad', 'entero', true],
            ['inventario_costo_unitario', 'inventario.costo_unitario', 'Costo unitario', 'importe', true]],
        banco: [['banco_nombre', 'banco.nombre', 'Banco', 'text', true], ['banco_numero', 'banco.numero', 'Número de cuenta', 'text'],
            ['saldo_inicial', 'saldo_inicial', 'Saldo en libros', 'importe', true],
            ['banco_saldo_extracto', 'banco.saldo_extracto', 'Saldo del extracto', 'importe'],
            ['banco_fecha_extracto', 'banco.fecha_extracto', 'Fecha del extracto', 'date']],
        activo: [['activo_descripcion', 'activo.descripcion', 'Descripción', 'text', true],
            ['activo_fecha_adquisicion', 'activo.fecha_adquisicion', 'Fecha de adquisición', 'date'],
            ['activo_costo', 'activo.costo', 'Costo', 'importe'],
            ['activo_depreciacion_acumulada', 'activo.depreciacion_acumulada', 'Depreciación acumulada', 'importe'],
            ['activo_vida_util_meses', 'activo.vida_util_meses', 'Vida útil (meses)', 'entero'],
            ['saldo_inicial', 'saldo_inicial', 'Saldo al corte', 'importe', true]],
        tributario: [['tributario_concepto', 'tributario.concepto', 'Concepto', 'concepto', true],
            ['tributario_periodo', 'tributario.periodo', 'Período (AAAA-MM)', 'mes', true],
            ['tributario_formulario', 'tributario.formulario', 'Formulario', 'text'],
            ['tributario_casillero', 'tributario.casillero', 'Casillero', 'text'],
            ['tributario_fuente', 'tributario.fuente', 'Fuente', 'text'],
            ['saldo_inicial', 'saldo_inicial', 'Saldo al corte', 'importe', true]]
    };
    // Las columnas del archivo de cada grupo con su texto (auxiliares_importar.COLUMNAS).
    const COLUMNAS = {
        cartera: [['identificacion', 'Identificación'], ['nombre', 'Nombre'], ['tipo_identificacion', 'Tipo de identificación'],
            ['documento_tipo', 'Tipo de documento'], ['numero', 'Número'], ['fecha', 'Fecha'], ['vencimiento', 'Vencimiento'],
            ['saldo', 'Saldo'], ['total', 'Total'], ['clave_acceso', 'Clave de acceso']],
        inventario: [['codigo', 'Código del producto'], ['almacen', 'Almacén'], ['cantidad', 'Cantidad'], ['costo', 'Costo unitario']]
    };
    // Lo que añade esta ola a la historia de la apertura (EventoApertura.accion), con su nombre.
    const ACCIONES_DEL_HISTORIAL = {auxiliares_agregados: 'Detalle agregado', auxiliares_reemplazados: 'Detalle reemplazado',
        auxiliar_anulado: 'Auxiliar anulado', auxiliar_vinculado: 'Auxiliar vinculado', auxiliar_desvinculado: 'Auxiliar desvinculado',
        auxiliar_completado: 'Auxiliar completado', partidas_agregadas: 'Partidas del banco agregadas',
        partida_anulada: 'Partida anulada', vinculo_roto: 'Vínculo roto detectado',
        guarda_importacion_cambiada: 'Guarda de la importación cambiada',
        auxiliar_de_cuenta_cambiado: 'Auxiliar de una cuenta cambiado'};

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

    function grupo(naturaleza) {
        return DE_TERCERO.indexOf(naturaleza) !== -1 ? 'cartera' : naturaleza;
    }

    function camposDe(naturaleza) {
        return CAMPOS[grupo(naturaleza)] || [];
    }

    function importable(naturaleza) {
        return IMPORTABLES.indexOf(naturaleza) !== -1;
    }

    // ---------------------------------------------------------------- permisos y capacidades

    /* Lo que el panel deja hacer: la acción del rol en la apertura (`funciones.apertura.acciones.preparar`, falsa con el
       plan vencido) y la capacidad que trae la lista (`capacidades {agregar, reemplazar, importar}` de GET auxiliares/,
       que ya mira el estado de la apertura y la licencia). Las dos. */
    function acciones(funcion, capacidades) {
        const preparar = !!((funcion && funcion.acciones) || {}).preparar;
        const c = capacidades || {};
        return {agregar: preparar && !!c.agregar, reemplazar: preparar && !!c.reemplazar, importar: preparar && !!c.importar};
    }

    /* Las acciones de un auxiliar: las que trae (`capacidades` de cada fila) solo si el rol prepara la apertura. */
    function accionesDelAuxiliar(funcion, auxiliar) {
        const preparar = !!((funcion && funcion.acciones) || {}).preparar;
        const c = (auxiliar && auxiliar.capacidades) || {};
        return {anular: preparar && !!c.anular, vincular: preparar && !!c.vincular, desvincular: preparar && !!c.desvincular,
            completar: preparar && !!c.completar, partidas: preparar && !!c.partidas};
    }

    // ---------------------------------------------------------------- las líneas con detalle

    /* Las líneas de la apertura que piden detalle (no retiradas, con cuenta y con `detalle`) con su conciliación de GET
       auxiliares/ (`conciliacion[]`, por `linea_id`): `[{linea, conciliacion}]`, en el orden de las líneas. Una línea con
       auxiliares cuya cuenta ya no declara detalle sale también (la conciliación la trae: `no_concilia`). */
    function lineasConDetalle(lineas, conciliacion) {
        const porLinea = {};
        (conciliacion || []).forEach(function (c) { porLinea[c.linea_id] = c; });
        return (lineas || []).filter(function (l) {
            return !l.retirada && l.cuenta && (l.detalle || porLinea[l.id]);
        }).map(function (l) { return {linea: l, conciliacion: porLinea[l.id] || null}; });
    }

    /* «Falta detallar 1.000,00», «Sobra 500,00», «Detalle completo» o «Importe pendiente» de una conciliación
       (diferencia = I + J − A: positiva falta, negativa sobra; null = el importe de la línea no se conoce). `importe` es
       el formateador (fp.formato.importe). */
    function textoDeDiferencia(conciliacion, importe) {
        if (!conciliacion) return 'Sin detalle';
        const d = conciliacion.diferencia;
        if (d === null || d === undefined) return 'Importe pendiente: el saldo de la línea no se conoce';
        if (/^-/.test(String(d))) return 'Sobra ' + importe(String(d).slice(1));
        if (/^0+(?:\.0+)?$/.test(String(d))) return 'Detalle completo';
        return 'Falta detallar ' + importe(d);
    }

    // ---------------------------------------------------------------- captura a mano

    function poner(objeto, clave, valor) {
        const partes = clave.split('.');
        let nodo = objeto;
        for (let i = 0; i < partes.length - 1; i++) {
            nodo[partes[i]] = nodo[partes[i]] || {};
            nodo = nodo[partes[i]];
        }
        nodo[partes[partes.length - 1]] = valor;
    }

    /* Una fila de la captura vacía (nada escrito en ningún campo): no se envía. */
    function filaVacia(naturaleza, fila) {
        return camposDe(naturaleza).every(function (c) { return !limpio(fila[c[0]]); });
    }

    /* El producto escrito en la captura (`código · nombre` de la lista de GET kardex/productos/, o el código solo) → su
       id; '' si está vacío; null si no es de la lista. */
    function resolverProducto(escrito, productos) {
        const valor = limpio(escrito);
        if (!valor) return '';
        const lista = productos || [];
        const exacto = lista.find(function (p) { return etiquetaDeProducto(p) === valor; })
            || lista.find(function (p) { return p.codigo === valor; })
            || lista.find(function (p) { return p.codigo === valor.split(' · ')[0]; });
        return exacto ? exacto.id : null;
    }

    function etiquetaDeProducto(producto) {
        return producto ? producto.codigo + ' · ' + producto.nombre : '';
    }

    /* Los auxiliares de la captura a mano para POST apertura/<id>/auxiliares/ (`auxiliares[]` del cuerpo) y `posiciones`
       (posición enviada → posición en la tabla, para llevar los errores `auxiliares.<i>…` a su fila). `filas`: lo escrito
       en cada fila (`{nombre del campo: valor}`; en cartera, además `cxc_id`/`cxp_id` de «vincular con la cuenta …» y
       `distinto_de_operativo` + `nota` de «es otro documento»). Lo vacío no se envía; una fila vacía tampoco. Los errores
       de lo que se revisa aquí (producto que no es de la lista) van en `errores` con la clave de la tabla. */
    function cuerpoDeAgregar(naturaleza, filas, productos) {
        const auxiliares = [], posiciones = [], errores = {};
        (filas || []).forEach(function (fila, i) {
            if (filaVacia(naturaleza, fila) && !fila.cxc_id && !fila.cxp_id) return;
            const auxiliar = {};
            camposDe(naturaleza).forEach(function (c) {
                let valor = fila[c[0]];
                if (c[3] === 'producto') {
                    const id = resolverProducto(valor, productos);
                    if (id === null) errores['auxiliares.' + i + '.' + c[0]] = [TEXTO_PRODUCTO_FUERA];
                    if (id) poner(auxiliar, c[1], id);
                    return;
                }
                valor = limpio(valor);
                if (valor) poner(auxiliar, c[1], valor);
            });
            if (grupo(naturaleza) === 'cartera') {
                const campo = naturaleza === 'cliente' ? 'cxc_id' : 'cxp_id';
                if (fila[campo]) auxiliar[campo] = Number(fila[campo]);
                if (fila.distinto_de_operativo) {
                    auxiliar.distinto_de_operativo = true;
                    auxiliar.nota = limpio(fila.nota);
                    if (!auxiliar.nota) errores['auxiliares.' + i + '.nota'] = [TEXTO_NOTA_DISTINTO];
                } else if (limpio(fila.nota)) {
                    auxiliar.nota = limpio(fila.nota);
                }
            }
            posiciones.push(i);
            auxiliares.push(auxiliar);
        });
        return {auxiliares: auxiliares, posiciones: posiciones, errores: errores};
    }

    /* Los errores del servidor para la captura (`auxiliares.<i>.<bloque>.<campo>`, `auxiliares.<i>.<campo>`,
       `auxiliares.<i>`) en la fila de la tabla (`posiciones[i]`) y con el nombre del campo de la pantalla
       (`auxiliares.<fila>.<bloque>_<campo>`). Lo que no es un campo de la fila va a `auxiliares.<fila>.fila` (la celda
       de la fila); lo demás (`linea_id`, `modo`, `auxiliares`) queda igual. */
    function erroresDeLaCaptura(naturaleza, errores, posiciones) {
        const nombres = camposDe(naturaleza).map(function (c) { return c[0]; }).concat(['nota', 'cxc_id', 'cxp_id']);
        const porClave = {};
        camposDe(naturaleza).forEach(function (c) { porClave[c[1]] = c[0]; });
        const resultado = {};
        Object.keys(errores || {}).forEach(function (clave) {
            const m = /^auxiliares\.(\d+)(?:\.(.+))?$/.exec(clave);
            let destino = clave;
            if (m) {
                const fila = posiciones && posiciones[Number(m[1])] !== undefined ? posiciones[Number(m[1])] : Number(m[1]);
                const resto = m[2] || '';
                const nombre = porClave[resto] || resto.replace(/\./g, '_');
                destino = 'auxiliares.' + fila + '.' + (nombres.indexOf(nombre) !== -1 ? nombre : 'fila');
            }
            resultado[destino] = (resultado[destino] || []).concat(errores[clave]);
        });
        return resultado;
    }

    /* Los documentos del 409 `auxiliar_duplica_operativo` de una alta (`documentos: [{posicion, cxc_id | cxp_id,
       numero}]`), por la fila de la tabla: `{fila: {campo: 'cxc_id' | 'cxp_id', id, numero}}`. */
    function duplicadosDeLaCaptura(datos, posiciones) {
        const porFila = {};
        ((datos && datos.documentos) || []).forEach(function (d) {
            const fila = posiciones && posiciones[d.posicion] !== undefined ? posiciones[d.posicion] : d.posicion;
            const campo = d.cxc_id !== undefined ? 'cxc_id' : 'cxp_id';
            porFila[fila] = {campo: campo, id: d[campo], numero: d.numero};
        });
        return porFila;
    }

    // ---------------------------------------------------------------- operaciones sobre un auxiliar

    /* El cuerpo de desvincular (sin `version`): el motivo y, si se declara que es otro documento, la casilla con su nota
       (decisión del orquestador, ola 3: con la cuenta abierta o ya saldada, el servidor la pide en el mismo envío). */
    function cuerpoDeDesvincular(valores) {
        const cuerpo = {motivo: limpio(valores.motivo)};
        if (valores.distinto) {
            cuerpo.distinto_de_operativo = true;
            cuerpo.nota = limpio(valores.nota);
        }
        return cuerpo;
    }

    /* El 409 `auxiliar_duplica_operativo` de desvincular: la cuenta de la aplicación que sigue existiendo, `{campo, id,
       numero}`, o null si la respuesta es otra cosa. */
    function duplicadoDeDesvincular(respuesta) {
        if (!respuesta || respuesta.codigo !== 'auxiliar_duplica_operativo' || !respuesta.datos) return null;
        const d = (respuesta.datos.documentos || [])[0];
        if (!d) return null;
        const campo = d.cxc_id !== undefined ? 'cxc_id' : 'cxp_id';
        return {campo: campo, id: d[campo], numero: d.numero};
    }

    /* El cuerpo de completar (sin `version`): solo los campos escritos, de los que el auxiliar tiene pendientes. */
    function cuerpoDeCompletar(pendiente, valores) {
        const campos = {};
        (pendiente || []).forEach(function (campo) {
            const valor = limpio(valores[campo]);
            if (valor) campos[campo] = valor;
        });
        return {campos: campos};
    }

    /* Las partidas de banco que se envían (`[{tipo, sentido?, fecha?, referencia?, descripcion?, importe}]`), sin las
       filas vacías, y `posiciones` (posición enviada → fila de la tabla). El sentido solo va con «otra» (los otros dos
       tipos ya lo dicen). */
    function cuerpoDePartidas(filas) {
        const partidas = [], posiciones = [];
        (filas || []).forEach(function (fila, i) {
            if (!limpio(fila.importe) && !limpio(fila.referencia) && !limpio(fila.descripcion) && !fila.fecha) return;
            const partida = {tipo: fila.tipo || 'deposito_transito', importe: limpio(fila.importe)};
            if (partida.tipo === 'otra' && fila.sentido) partida.sentido = fila.sentido;
            ['fecha', 'referencia', 'descripcion'].forEach(function (campo) {
                const valor = limpio(fila[campo]);
                if (valor) partida[campo] = valor;
            });
            posiciones.push(i);
            partidas.push(partida);
        });
        return {partidas: partidas, posiciones: posiciones};
    }

    /* `partidas.<i>.<campo>` → `partidas.<fila>.<campo>`. */
    function erroresDePartidas(errores, posiciones) {
        const resultado = {};
        Object.keys(errores || {}).forEach(function (clave) {
            const m = /^partidas\.(\d+)(\..+)?$/.exec(clave);
            const destino = m && posiciones && posiciones[Number(m[1])] !== undefined
                ? 'partidas.' + posiciones[Number(m[1])] + (m[2] || '.fila') : clave;
            resultado[destino] = (resultado[destino] || []).concat(errores[clave]);
        });
        return resultado;
    }

    // ---------------------------------------------------------------- un auxiliar en la tabla

    /* Lo que identifica a un auxiliar en una línea de la tabla, según su naturaleza. */
    function descripcionDe(auxiliar) {
        const a = auxiliar || {};
        if (a.tercero) {
            return {principal: a.tercero.nombre + ' · ' + a.tercero.identificacion,
                secundario: [a.documento && a.documento.numero ? 'Documento ' + a.documento.numero : 'Sin número',
                    a.documento && a.documento.fecha ? 'del ' + a.documento.fecha : '',
                    a.documento && a.documento.vencimiento ? 'vence el ' + a.documento.vencimiento : ''].filter(Boolean).join(' · ')};
        }
        if (a.inventario) {
            const p = a.inventario.producto || {};
            return {principal: (p.codigo || '—') + ' · ' + (p.nombre || '') + (p.existe === false ? ' (ya no está en el catálogo)' : ''),
                secundario: a.inventario.cantidad + ' × ' + a.inventario.costo_unitario + ' · ' + (a.inventario.almacen || 'principal')};
        }
        if (a.banco) return {principal: a.banco.nombre + (a.banco.numero ? ' · ' + a.banco.numero : ''), secundario: ''};
        if (a.activo) return {principal: a.activo.descripcion, secundario: a.activo.fecha_adquisicion ? 'Adquirido el ' + a.activo.fecha_adquisicion : ''};
        if (a.tributario) {
            return {principal: texto(CONCEPTOS, a.tributario.concepto), secundario: [a.tributario.periodo,
                a.tributario.formulario ? 'formulario ' + a.tributario.formulario : '',
                a.tributario.casillero ? 'casillero ' + a.tributario.casillero : ''].filter(Boolean).join(' · ')};
        }
        return {principal: '—', secundario: ''};
    }

    /* El vínculo de un documento con la aplicación, para leerlo: `{texto, url, estado}` o null si es propio. */
    function textoDeVinculo(vinculo, importe) {
        if (!vinculo) return null;
        const que = vinculo.tipo === 'cxc' ? 'la cuenta por cobrar' : 'la cuenta por pagar';
        if (vinculo.estado === 'roto') {
            return {estado: 'roto', url: null, texto: 'Vínculo roto: ' + que + ' ' + (vinculo.numero || vinculo.id)
                + ' ya no existe en la aplicación. Desvincúlalo con su motivo para que el documento se cobre aquí.'};
        }
        let t = 'Se cobra o paga en ' + que + ' ' + (vinculo.numero || vinculo.id) + ' de la aplicación';
        if (vinculo.estado === 'no_concilia') {
            t += ' (al corte tenía ' + importe(vinculo.saldo_operativo_al_corte) + ')';
        }
        return {estado: vinculo.estado, url: vinculo.url || null, texto: t + '.'};
    }

    // ---------------------------------------------------------------- importar por archivo

    /* Lo que se revisa de un archivo antes de subirlo (el servidor lo vuelve a revisar todo): que haya uno, su extensión y
       su peso frente al límite de la importación de auxiliares (`fp.pagina.limites.auxiliares`, 5 MB y 20 000 filas) y al
       de nginx (`peticion`, 10 MB). Devuelve el texto del problema o null. */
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
                + Math.round(maximo / MB) + ' MB: ' + ((limite && limite.texto) || 'divídelo e inténtalo de nuevo.');
        }
        if (archivo.size === 0) return 'El archivo está vacío.';
        return null;
    }

    /* Los textos de un archivo rechazado: 400 con `errores.archivo` (P9; también los tabuladores), y el 413 de nginx, que no
       es JSON. */
    function erroresDelArchivo(respuesta) {
        if (respuesta.tipo === 'grande') return {archivo: [respuesta.texto]};
        const errores = Object.assign({}, respuesta.errores || {});
        if (!errores.archivo && ['formato', 'archivo_grande', 'demasiadas_filas'].indexOf(respuesta.codigo) !== -1) {
            errores.archivo = [respuesta.texto];
        }
        return errores;
    }

    /* Los lotes de auxiliares de la apertura (`archivos[]` de GET apertura/<id>/, `clase: importacion`, `tipo:
       auxiliares`): detallan los saldos, no son su respaldo ni un archivo de saldos. */
    function lotesDeAuxiliares(archivos) {
        return (archivos || []).filter(function (a) { return a.clase === 'importacion' && a.tipo === 'auxiliares'; });
    }

    /* Un lote ya aplicado (`estado: aplicado`): su resumen es el que se guardó al aplicarlo. */
    function aplicado(lote) {
        return !!lote && lote.estado === 'aplicado';
    }

    /* El resumen de un lote para leerlo: en vista previa, cuántas filas están listas, con error y omitidas, el saldo que
       suman y cuántas ya están en la línea; aplicado, «Aplicado por … el …: N creados, M omitidas» (`fechaHora`:
       fp.formato.fechaHora; `importe`: fp.formato.importe). */
    function textoDelLote(lote, fechaHora, importe) {
        const r = (lote && lote.resumen) || {};
        if (aplicado(lote)) {
            const partes = [plural(r.creados || 0, 'auxiliar creado', 'auxiliares creados')];
            if (r.omitidas) partes.push(plural(r.omitidas, 'fila omitida', 'filas omitidas'));
            if (r.anulados) partes.push(plural(r.anulados, 'anulado por el reemplazo', 'anulados por el reemplazo'));
            return 'Aplicado por ' + (lote.aplicado_por || '—') + ' el ' + fechaHora(lote.aplicado_en) + ' (' + (r.modo === 'reemplazar'
                ? 'reemplazando el detalle' : 'agregado al detalle') + '): ' + partes.join(', ') + '; suma ' + importe(r.saldo) + '.';
        }
        const partes = [plural(r.validas || 0, 'fila lista', 'filas listas'), plural(r.con_error || 0, 'con error', 'con error'),
            plural(r.omitidas || 0, 'omitida', 'omitidas')];
        let t = r.filas !== undefined ? plural(r.filas, 'fila leída', 'filas leídas') + ': ' + partes.join(', ') : partes.join(', ');
        if (r.saldo !== undefined) t += '; las listas suman ' + importe(r.saldo);
        if (r.en_la_linea) t += '. La línea ya tiene ' + plural(r.en_la_linea, 'auxiliar', 'auxiliares')
            + ': con «reemplazar» se anulan y quedan los del archivo; con «agregar» saldrán repetidos';
        return t + '.';
    }

    /* Las decisiones por fila de un lote que se envían al aplicar, ordenadas por fila (`[{fila, omitir: true, motivo}]`), y
       `posiciones` (posición enviada → fila) para llevar `decisiones.<i>.motivo` a su fila. `locales`: `{fila: {omitir,
       motivo}}` (lo decidido en la pantalla: vive aquí hasta que el lote se aplica). */
    function decisionesDelLote(locales) {
        const filas = Object.keys(locales || {}).map(Number).filter(function (n) { return isFinite(n); }).sort(function (a, b) { return a - b; });
        const decisiones = [], posiciones = [];
        filas.forEach(function (fila) {
            const d = locales[fila] || {};
            if (!d.omitir) return;
            posiciones.push(fila);
            decisiones.push({fila: fila, omitir: true, motivo: limpio(d.motivo)});
        });
        return {decisiones: decisiones, posiciones: posiciones};
    }

    /* Los errores de aplicar un lote, cada uno en su fila de la tabla: `filas.<n>.<…>` y `filas.<n>` →
       `filas.<n>.fila` (la celda de la fila: en el lote no se escribe cada dato); `decisiones.<i>.<campo>` →
       `filas.<fila>.<campo>` (el motivo de esa fila). `columnas.<dato>` y lo demás quedan igual. */
    function erroresDelLote(errores, posiciones) {
        const resultado = {};
        Object.keys(errores || {}).forEach(function (clave) {
            let destino = clave;
            const fila = /^filas\.(\d+)(?:\..+)?$/.exec(clave);
            const decision = /^decisiones\.(\d+)(?:\.(\w+))?$/.exec(clave);
            if (fila) destino = 'filas.' + fila[1] + '.fila';
            else if (decision && posiciones && posiciones[Number(decision[1])] !== undefined) {
                destino = 'filas.' + posiciones[Number(decision[1])] + '.' + (decision[2] === 'motivo' ? 'motivo' : 'fila');
            }
            resultado[destino] = (resultado[destino] || []).concat(errores[clave]);
        });
        return resultado;
    }

    /* Las columnas elegidas, si son otras que las del lote (solo entonces van en el envío): `{dato: encabezado | null}`. */
    function columnasCambiadas(lote, elegidas) {
        const actuales = (lote && lote.columnas) || {};
        const nuevas = {};
        let cambio = false;
        ((lote && lote.columnas_posibles) || Object.keys(actuales)).forEach(function (campo) {
            const valor = elegidas && elegidas[campo] ? elegidas[campo] : null;
            nuevas[campo] = valor;
            if (valor !== (actuales[campo] || null)) cambio = true;
        });
        return cambio ? nuevas : null;
    }

    // ---------------------------------------------------------------- lo que el asistente pinta del servidor unido

    /* Las filas de productos de una advertencia o un bloqueo del inventario (P2): `[{id, codigo, nombre, texto, kardex,
       compras: [{id, numero, url}]}]`. Las advertencias traen objetos (`{producto, …, texto}` o, en
       `producto_no_inventariado`, `{id, codigo, nombre}`); los bloqueos, solo ids. `kardex` = el enlace al kardex del
       producto. */
    function filasDeProductos(aviso, conocidos) {
        return ((aviso && aviso.productos) || []).map(function (p) {
            const producto = typeof p === 'object' && p !== null ? (p.producto || p) : Object.assign({id: p}, (conocidos || {})[p] || {});
            const id = producto.id;
            return {id: id, codigo: producto.codigo || null, nombre: producto.nombre || null,
                texto: (typeof p === 'object' && p !== null && p.texto) || null,
                kardex: id !== undefined && id !== null ? '/contabilidad/kardex/?producto=' + encodeURIComponent(id) : null,
                compras: ((typeof p === 'object' && p !== null && p.compras) || []).map(function (c) {
                    return {id: c.id, numero: c.numero, url: '/pos/purchase/complete/' + encodeURIComponent(c.id) + '/'};
                })};
        });
    }

    /* El código y el nombre de los productos que traen las advertencias y los bloqueos de una validación (`{id: {codigo,
       nombre}}`), para nombrar los de un bloqueo que solo trae ids. */
    function productosConocidos(avisos) {
        const conocidos = {};
        (avisos || []).forEach(function (a) {
            ((a && a.productos) || []).forEach(function (p) {
                const producto = typeof p === 'object' && p !== null ? (p.producto || p) : null;
                if (producto && producto.id !== undefined && producto.codigo) conocidos[producto.id] = {codigo: producto.codigo, nombre: producto.nombre};
            });
        });
        return conocidos;
    }

    /* Los movimientos del bloqueo `saldo_inicial_posterior` que se anulan en el kardex: los de `movimientos` que no están
       en `de_otra_apertura` (esos no se anulan desde el kardex: se reversa o sustituye la apertura que los registró). */
    function movimientosAnulables(bloqueo) {
        const otros = (bloqueo && bloqueo.de_otra_apertura) || [];
        return ((bloqueo && bloqueo.movimientos) || []).filter(function (id) { return otros.indexOf(id) === -1; });
    }

    /* La acción que sugiere una advertencia del inventario, con su enlace (la que ya existe en la aplicación). */
    function accionDelInventario(codigo) {
        if (codigo === 'stock_no_concilia') return {texto: 'Registrar un ajuste de stock', url: '/pos/product/stock/adjustment/'};
        return null;
    }

    /* Las cuentas de control de un ámbito de la cobertura o de un bloqueo (P3): `[{codigo, nombre, importe, ajustes,
       detallado, diferencia, estado, efecto, texto}]`, con el texto de lo que pasa en cada una según su `efecto`. */
    function cuentasDeControl(bloque, importe) {
        return ((bloque && bloque.cuentas) || []).map(function (c) {
            const cuenta = c.cuenta || {};
            const diferencia = textoDeDiferencia(c, importe);
            let que = diferencia;
            if (c.efecto === 'advertencia') que = diferencia + ': al confirmar hay que aceptarla incompleta';
            else if (c.efecto === 'bloqueo') que = diferencia + ': impide enviar y confirmar';
            else if (c.efecto === 'aceptada') que = 'Incompleto aceptado al confirmar';
            else if (c.estado === 'incompleto' || c.estado === 'sin_detalle') que = diferencia + ' (quedó así después de confirmar)';
            return {linea_id: c.linea_id, codigo: cuenta.codigo || '', nombre: cuenta.nombre || '', importe: c.importe,
                ajustes: c.ajustes, detallado: c.detallado, diferencia: c.diferencia, estado: c.estado, efecto: c.efecto || null,
                texto: que};
        });
    }

    /* «Falta 3.500,00 · sobra 0,00» de un ámbito (P3; null = desconocido). */
    function textoFaltaSobra(bloque, importe) {
        if (!bloque || (bloque.falta === undefined && bloque.sobra === undefined)) return '';
        if (bloque.falta === null || bloque.sobra === null) return 'Falta o sobra: pendiente (hay importes sin dato)';
        const cero = function (v) { return /^-?0+(?:\.0+)?$/.test(String(v)); };
        if (cero(bloque.falta) && cero(bloque.sobra)) return 'Nada por detallar: el detalle explica los saldos';
        if (cero(bloque.sobra)) return 'Falta detallar ' + importe(bloque.falta);
        if (cero(bloque.falta)) return 'Sobra ' + importe(bloque.sobra);
        return 'Falta detallar ' + importe(bloque.falta) + ' · sobra ' + importe(bloque.sobra);
    }

    /* La marca de una línea de la apertura confirmada cuyo detalle fijado ya no es el auxiliar que su cuenta declara hoy
       (P8): «La cuenta declara hoy: Proveedores» o null. */
    function textoDetalleDifiere(linea, detalles) {
        if (!linea || linea.detalle_difiere !== true) return null;
        const hoy = linea.auxiliar_de_la_cuenta;
        return 'La cuenta declara hoy: ' + (hoy ? (detalles[hoy] || hoy) : 'ningún auxiliar') + '. La apertura conserva su detalle; '
            + 'adoptar el nuevo es sustituir la apertura.';
    }

    /* El texto del detalle `kardex` del evento `confirmada` (P2), o '' si no trae. */
    function textoDelKardex(kardex, fecha, importe) {
        if (!kardex) return '';
        if (kardex.modo === 'reiniciar_kardex') {
            return 'Se registró el saldo inicial de ' + plural(kardex.productos || 0, 'producto', 'productos') + ' en el kardex con fecha '
                + fecha(kardex.fecha) + ' (' + plural(kardex.unidades || 0, 'unidad', 'unidades') + ', ' + importe(kardex.valor) + ').';
        }
        return 'Con «solo conciliar» el kardex no cambió (' + plural(kardex.productos || 0, 'producto', 'productos') + ' del inventario inicial).';
    }

    /* Lo que dice un evento de la historia que añade esta ola (P1, P7, P8), o '' (los de antes los resume apertura.js). */
    function textoDelEvento(evento, formatos) {
        const d = (evento && evento.detalle) || {};
        const f = formatos || {};
        const importe = f.importe || function (v) { return v; };
        switch (evento && evento.accion) {
        case 'auxiliares_agregados':
        case 'auxiliares_reemplazados':
            return plural(d.creados || 0, 'auxiliar', 'auxiliares') + (d.anulados ? ' (' + plural(d.anulados, 'anulado', 'anulados') + ')' : '')
                + ' por ' + importe(d.saldo) + (d.lote_id ? ', desde un archivo' : '');
        case 'auxiliar_anulado':
            return 'Auxiliar ' + d.auxiliar_id + (d.motivo ? ': ' + d.motivo : '');
        case 'auxiliar_vinculado':
            return 'Auxiliar ' + d.auxiliar_id + ' con la cuenta ' + (d.numero || d.nuevo);
        case 'auxiliar_desvinculado': {
            const distinto = (d.cambios || []).some(function (c) { return c.campo === 'distinto_de_operativo' || c.campo === 'nota'; });
            return 'Auxiliar ' + d.auxiliar_id + ' de la cuenta ' + (d.numero || d.anterior) + (d.roto ? ' (vínculo roto)' : '')
                + (d.motivo ? ': ' + d.motivo : '') + (distinto ? '. Declarado distinto del documento de la aplicación' : '');
        }
        case 'auxiliar_completado': {
            const campo = COMPLETABLES.find(function (c) { return c[0] === d.campo; });
            return 'Auxiliar ' + d.auxiliar_id + ': ' + (campo ? campo[1].toLowerCase() : d.campo) + ' '
                + (d.nuevo === null || d.nuevo === undefined ? '' : d.nuevo) + (d.origen && d.origen.tipo ? ' (de ' + d.origen.tipo + ')' : '');
        }
        case 'partidas_agregadas':
            return plural((d.partidas || []).length, 'partida', 'partidas') + ' del auxiliar ' + d.auxiliar_id + ' por ' + importe(d.importe);
        case 'partida_anulada':
            return 'Partida ' + (d.partida_id || '') + (d.motivo ? ': ' + d.motivo : '');
        case 'vinculo_roto':
            return 'Auxiliar ' + d.auxiliar_id + ': la cuenta ' + (d.vinculo_numero || d.id) + ' ya no existe en la aplicación';
        case 'guarda_importacion_cambiada':
            return (d.activa ? 'Encendida' : 'Apagada') + (d.motivo ? ': ' + d.motivo : '');
        case 'auxiliar_de_cuenta_cambiado':
            return (evento.usuario || 'Alguien') + ' cambió el auxiliar de la cuenta ' + d.codigo + ' de «' + (d.anterior || 'ninguno')
                + '» a «' + (d.nuevo || 'ninguno') + '» (' + (d.motivo || 'sin motivo') + '). '
                + (d.difiere ? 'La apertura conserva «' + (d.detalle_fijado || 'ninguno') + '».' : 'Vuelve a coincidir con la apertura.');
        default:
            return '';
        }
    }

    /* El texto del detalle de los auxiliares del evento `confirmada` (P1), o ''. */
    function textoDeLosAuxiliares(auxiliares, importe) {
        if (!auxiliares) return '';
        return 'Detalle confirmado: ' + plural(auxiliares.vigentes || 0, 'auxiliar', 'auxiliares') + ' en '
            + plural(auxiliares.lineas || 0, 'línea', 'líneas') + ' por ' + importe(auxiliares.detallado);
    }

    /* El cuerpo de la guarda de la importación (P7): `{version, activa, motivo}` (sin clave: la versión hace de candado). */
    function cuerpoDeGuarda(configuracion, valores) {
        return {version: configuracion ? configuracion.version : null, activa: !!valores.activa, motivo: limpio(valores.motivo)};
    }

    return {
        RUTAS: RUTAS, NATURALEZAS: NATURALEZAS, DE_TERCERO: DE_TERCERO, IMPORTABLES: IMPORTABLES, CONCEPTOS: CONCEPTOS,
        TIPOS_PARTIDA: TIPOS_PARTIDA, SENTIDOS: SENTIDOS, TIPOS_IDENTIFICACION: TIPOS_IDENTIFICACION, COMPLETABLES: COMPLETABLES,
        MODOS: MODOS, ESTADOS_LISTA: ESTADOS_LISTA, ESTADOS_DE_CONCILIACION: ESTADOS_DE_CONCILIACION,
        ESTADOS_DE_VINCULO: ESTADOS_DE_VINCULO, ESTADOS_DE_FILA: ESTADOS_DE_FILA, TONO: TONO, CAMPOS: CAMPOS, COLUMNAS: COLUMNAS,
        ACCIONES_DEL_HISTORIAL: ACCIONES_DEL_HISTORIAL,
        ruta: ruta, texto: texto, limpio: limpio, plural: plural, grupo: grupo, camposDe: camposDe, importable: importable,
        acciones: acciones, accionesDelAuxiliar: accionesDelAuxiliar, lineasConDetalle: lineasConDetalle,
        textoDeDiferencia: textoDeDiferencia, filaVacia: filaVacia, resolverProducto: resolverProducto,
        etiquetaDeProducto: etiquetaDeProducto, cuerpoDeAgregar: cuerpoDeAgregar, erroresDeLaCaptura: erroresDeLaCaptura,
        duplicadosDeLaCaptura: duplicadosDeLaCaptura, cuerpoDeDesvincular: cuerpoDeDesvincular,
        duplicadoDeDesvincular: duplicadoDeDesvincular, cuerpoDeCompletar: cuerpoDeCompletar, cuerpoDePartidas: cuerpoDePartidas,
        erroresDePartidas: erroresDePartidas, descripcionDe: descripcionDe, textoDeVinculo: textoDeVinculo,
        revisarArchivo: revisarArchivo, erroresDelArchivo: erroresDelArchivo, lotesDeAuxiliares: lotesDeAuxiliares,
        aplicado: aplicado, textoDelLote: textoDelLote, decisionesDelLote: decisionesDelLote, erroresDelLote: erroresDelLote,
        columnasCambiadas: columnasCambiadas, filasDeProductos: filasDeProductos, movimientosAnulables: movimientosAnulables,
        accionDelInventario: accionDelInventario, productosConocidos: productosConocidos, cuentasDeControl: cuentasDeControl, textoFaltaSobra: textoFaltaSobra,
        textoDetalleDifiere: textoDetalleDifiere, textoDelKardex: textoDelKardex, textoDelEvento: textoDelEvento,
        textoDeLosAuxiliares: textoDeLosAuxiliares, cuerpoDeGuarda: cuerpoDeGuarda
    };
}));
