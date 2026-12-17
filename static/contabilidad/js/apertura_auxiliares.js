/* Detalle de los saldos de la apertura (auxiliares) dentro del asistente de «Apertura contable» (recorrido contable,
   paquete U4). Lo carga apertura.html detrás de apertura.js y pinta en #fpAperturaAuxiliares (el marcado fijo está en la
   plantilla; las filas, aquí).
   API que consume (bajo /contabilidad/api/; FpAuxiliares.RUTAS): GET, POST apertura/<id>/auxiliares/ · POST
   apertura/auxiliares/<aux>/anular/, vincular/, desvincular/, completar/ y partidas/ · POST apertura/partidas/<id>/anular/ ·
   POST apertura/<id>/importar/ con tipo=auxiliares · GET apertura/importar/<lote>/ · GET kardex/productos/.

   Lo que hace: por cada línea que pide detalle, su conciliación (saldo, ajustes, explicado y lo que falta o sobra) y la
   tabla de sus auxiliares con sus acciones (anular, vincular, desvincular —con la cuenta de la aplicación abierta o ya
   saldada el servidor pide declarar que es otro documento, con su nota, en el mismo envío—, completar y partidas de banco);
   escribir el detalle a mano (los errores en su fila y su campo; el 409 `auxiliar_duplica_operativo` ofrece vincular con la
   cuenta o declarar que es otro documento); importar un archivo de cartera o de inventario con su vista previa, los errores
   por fila, `errores_generales`, omitir filas con su motivo (en memoria hasta aplicar) y el resumen de un lote aplicado; y
   los lotes de auxiliares de la apertura, aparte («detallan los saldos»).

   Contrato con apertura.js, por eventos del DOM en `#fpApertura`, para que ninguno pise lo del otro:
   - apertura.js emite `fp-apertura:estado` cada vez que lee o cambia la apertura y al cambiar de paso, con
     `detail = {apertura, lineas, capacidades, paso, configuracion, vigente, cobertura, archivos}`, y antes de emitirlo guarda
     ese último estado en `#fpApertura` (`raiz.fpEstado`): los dos guiones van con defer y la primera respuesta puede llegar
     antes de que este empiece a escuchar, así que al arrancar se pinta el que ya haya;
   - este archivo emite `fp-apertura:cambio` cuando cambia un auxiliar o sube un archivo (`detail = {apertura_id}`), y
     apertura.js vuelve a leer la apertura y sus líneas y publica otra vez.
   Su hoja es static/contabilidad/css/apertura_auxiliares.css (todo bajo `.fp-apertura #fpAperturaAuxiliares`).
   Todo lo común sale de window.FpContable (static/contabilidad/js/api.js): empresa en la consulta y en el cuerpo, CSRF,
   archivos, respuestas que no son JSON (413, sesión caducada, CSRF), 409, errores por campo, claves de envío y formato. La
   lógica sin DOM está en auxiliares_comun.js (window.FpAuxiliares). */
(function () {
    'use strict';
    const fp = window.FpContable;
    const X = window.FpAuxiliares;
    const raiz = document.getElementById('fpApertura'), panel = document.getElementById('fpAperturaAuxiliares');
    if (!fp || !raiz || !panel || !X) return;
    const $ = function (selector, base) { return (base || panel).querySelector(selector); };
    const $$ = function (selector, base) { return Array.prototype.slice.call((base || panel).querySelectorAll(selector)); };
    const nodo = fp.nodo, importe = fp.formato.importe, fecha = fp.formato.fecha, fechaHora = fp.formato.fechaHora;
    const limites = fp.pagina.limites || {};
    const funcionApertura = (fp.pagina.funciones || {}).apertura || {};
    const POR_PAGINA = 100;
    const NOMBRES = {};
    X.NATURALEZAS.forEach(function (par) { NOMBRES[par[0]] = par[1]; });

    const estado = {
        detalle: null,        // el último `fp-apertura:estado`
        aperturaId: null,     // la apertura que se está mostrando
        cargado: '',          // `<apertura>:<versión>:<línea>` de lo que se leyó
        version: 0,           // la versión de la apertura que devolvió el último cambio (se adelanta a la publicada)
        conciliacion: [],     // GET auxiliares/ sin línea: la conciliación de todas las líneas con detalle
        capacidades: {},      // las de la lista
        lineaId: null,        // la línea abierta
        lista: null,          // GET auxiliares/?linea=: sus auxiliares
        filtro: {estado: 'vigente', q: '', pagina: 1},
        abierta: null,        // `{id, accion}`: la acción abierta en una fila de la tabla
        duplicadoDesvincular: {},   // {auxiliar_id: {campo, id, numero}}: el 409 de desvincular, para declarar distinto
        captura: null,        // filas de la captura a mano abierta
        posiciones: [],       // posición enviada → fila de la captura
        duplicados: {},       // {fila: {campo, id, numero}}: el 409 de la última alta
        partidas: null,       // filas del formulario de partidas abierto
        productos: [],        // los de GET kardex/productos/ vistos
        lote: null,           // el lote de auxiliares abierto (vista previa o aplicado)
        decisiones: {},       // {fila: {omitir, motivo}}: lo decidido en la pantalla hasta aplicar
        columnas: null,       // columnas elegidas en la pantalla (null = las del lote)
        posicionesLote: []
    };
    const claveros = {captura: fp.clavero(), importar: fp.clavero(), aplicar: fp.clavero(), partidas: fp.clavero()};

    const formFiltro = $('[data-fp-aux-filtro]'), formCaptura = $('[data-fp-aux-captura]');
    const formImportar = $('[data-fp-aux-importar]'), formAplicar = $('[data-fp-aux-aplicar]');

    function vaciar(elemento) {
        while (elemento && elemento.firstChild) elemento.removeChild(elemento.firstChild);
        return elemento;
    }

    function tag(estadoDe, texto) {
        return nodo('span', {class: 'fp-work-tag', 'data-state': X.TONO[estadoDe] || null, text: texto});
    }

    function celda(etiqueta, hijos, extra) {
        return nodo('td', Object.assign({'data-label': etiqueta}, extra || {}), hijos);
    }

    function apertura() {
        return estado.detalle ? estado.detalle.apertura : null;
    }

    function version() {
        return Math.max(estado.version || 0, (apertura() || {}).version || 0);
    }

    function lineaAbierta() {
        return ((estado.detalle && estado.detalle.lineas) || []).find(function (l) { return l.id === estado.lineaId; }) || null;
    }

    function conciliacionDe(lineaId) {
        if (estado.lista && estado.lista.conciliacion) {
            const propia = estado.lista.conciliacion.find(function (c) { return c.linea_id === lineaId; });
            if (propia) return propia;
        }
        return estado.conciliacion.find(function (c) { return c.linea_id === lineaId; }) || null;
    }

    function naturalezaAbierta() {
        const c = conciliacionDe(estado.lineaId);
        const linea = lineaAbierta();
        return (c && c.naturaleza) || (linea && linea.detalle) || '';
    }

    function puede() {
        return X.acciones(funcionApertura, estado.capacidades);
    }

    /* Que apertura.js vuelva a leer la apertura y publique otra vez (contrato de eventos). */
    function avisarCambio(nuevaVersion) {
        if (nuevaVersion) estado.version = nuevaVersion;
        const a = apertura();
        raiz.dispatchEvent(new CustomEvent('fp-apertura:cambio', {detail: {apertura_id: a ? a.id : null}}));
    }

    /* Lo que hace el panel con una respuesta que no fue un éxito, en el formulario `contenedor`: los errores junto a su
       campo (lo escrito se conserva), y el resto con el cliente común. */
    function fallo(r, contenedor, errores) {
        if (r.tipo === 'validacion' || (r.tipo === 'no_existe' && Object.keys(r.errores || {}).length)) {
            const sueltos = contenedor ? fp.pintarErrores(contenedor, errores || r.errores) : [];
            fp.avisar(r.texto || 'Revisa los datos marcados.', 'error', {detalle: sueltos});
            return;
        }
        if (r.tipo === 'version' || r.tipo === 'estado') {
            fp.avisar(r.texto + ' Se vuelve a leer la apertura.', 'aviso');
            avisarCambio();
            return;
        }
        if (r.tipo === 'reintentar') {
            fp.avisar(r.texto + ' Pulsa otra vez el mismo botón: se repite el mismo envío, sin duplicar nada.', 'aviso');
            return;
        }
        fp.avisarDe(r);
    }

    // ---------------------------------------------------------------- leer

    function consultaDeLaLinea() {
        return {linea: estado.lineaId, estado: estado.filtro.estado, q: estado.filtro.q, pagina: estado.filtro.pagina,
            por_pagina: POR_PAGINA};
    }

    async function leer() {
        const a = apertura();
        if (!a) return;
        const clave = a.id + ':' + version() + ':' + (estado.lineaId || '') + ':' + JSON.stringify(estado.filtro);
        estado.cargado = clave;
        const pedidos = [fp.leer(X.ruta('auxiliares', a.id), {por_pagina: 1})];
        if (estado.lineaId) pedidos.push(fp.leer(X.ruta('auxiliares', a.id), consultaDeLaLinea()));
        const respuestas = await Promise.all(pedidos);
        if (estado.cargado !== clave) return;   // llegó otra lectura después
        if (!respuestas[0].ok) {
            fp.avisarDe(respuestas[0]);
        } else {
            estado.conciliacion = respuestas[0].datos.conciliacion || [];
            estado.capacidades = respuestas[0].datos.capacidades || {};
        }
        if (respuestas[1]) {
            if (respuestas[1].ok) {
                estado.lista = respuestas[1].datos;
                estado.capacidades = respuestas[1].datos.capacidades || estado.capacidades;
            } else {
                fp.avisarDe(respuestas[1]);
            }
        }
        pintar();
        panel.dataset.fpLecturas = String((Number(panel.dataset.fpLecturas) || 0) + 1);
    }

    function alCambiarLaApertura(detalle) {
        estado.detalle = detalle || null;
        const a = apertura();
        if (!a) {
            estado.lineaId = null;
            estado.lista = null;
            estado.lote = null;
            pintar();
            return;
        }
        if (a.id !== estado.aperturaId) {   // otra apertura (descartada y creada otra, o la confirmada): se empieza de cero
            Object.assign(estado, {aperturaId: a.id, version: 0, lineaId: null, lista: null, lote: null, captura: null, abierta: null,
                duplicados: {}, duplicadoDesvincular: {}, cargado: ''});
        }
        if (detalle.paso !== 'auxiliares') return;   // fuera de su paso el panel está oculto: no se lee nada
        const clave = a.id + ':' + version() + ':' + (estado.lineaId || '') + ':' + JSON.stringify(estado.filtro);
        if (clave !== estado.cargado) leer();
        else pintar();
    }

    // ---------------------------------------------------------------- pintar

    function pintar() {
        const a = apertura();
        panel.dataset.fpEstado = a ? a.estado : 'sin_apertura';
        pintarResumen();
        pintarArchivos();
        pintarLinea();
        pintarLote();
    }

    function notaDelEstado(a) {
        if (!a) return '';
        if (a.estado === 'en_revision') return 'En revisión: el detalle no cambia (es lo que se revisa). Para corregirlo, devuélvela a borrador.';
        if (a.estado === 'confirmada') return 'Confirmada: se agrega lo que falta, se completan los datos vacíos, se vincula o se anula. Un cambio de importe es un ajuste de la apertura.';
        if (!puede().agregar) return 'Tu perfil o el plan solo permiten consultar el detalle.';
        return 'Escribe o importa el detalle de cada cuenta. Registrarlo no crea otra venta, compra, cobro ni movimiento de inventario: explica el saldo que ya está en la apertura.';
    }

    function pintarResumen() {
        const cuerpo = vaciar($('[data-fp-aux-lineas]'));
        const a = apertura();
        $('[data-fp-aux-nota]').textContent = notaDelEstado(a);
        const etiqueta = $('[data-fp-aux-estado]');
        if (!a) {
            etiqueta.textContent = '';
            return;
        }
        const filas = X.lineasConDetalle(estado.detalle.lineas, estado.conciliacion);
        const completas = filas.filter(function (f) { return f.conciliacion && f.conciliacion.estado === 'conciliada'; }).length;
        etiqueta.textContent = filas.length ? completas + ' de ' + filas.length + ' con el detalle completo' : 'sin cuentas con detalle';
        etiqueta.setAttribute('data-state', filas.length && completas === filas.length ? 'completada' : 'pendiente');
        if (!filas.length) {
            cuerpo.appendChild(nodo('tr', {}, [nodo('td', {colspan: '6'}, [nodo('span', {text: 'Ninguna línea de la apertura pide detalle: sus cuentas no declaran auxiliar (clientes, proveedores, inventario, bancos, activos o tributario). '}),
                nodo('a', {href: fp.paginaUrl('cuentas'), text: 'Se declara en el plan de cuentas'})])]));
            return;
        }
        filas.forEach(function (f) {
            const c = f.conciliacion || {}, l = f.linea;
            const abierta = l.id === estado.lineaId;
            cuerpo.appendChild(nodo('tr', {'data-linea': String(l.id), class: abierta ? 'aux-abierta' : null}, [
                celda('Cuenta', [nodo('span', {text: l.cuenta.codigo + ' · ' + l.cuenta.nombre})]),
                celda('Detalle', [nodo('span', {text: NOMBRES[c.naturaleza || l.detalle] || '—'}), ' ',
                    tag(c.estado || 'sin_detalle', X.ESTADOS_DE_CONCILIACION[c.estado] || 'Falta el detalle')]),
                celda('Saldo en la apertura', [nodo('span', {class: 'fp-work-money', text: importe(c.importe === undefined ? null : c.importe)}),
                    c.ajustes && !/^-?0+(\.0+)?$/.test(c.ajustes) ? nodo('small', {text: 'Ajustes ' + importe(c.ajustes)}) : null]),
                celda('Explicado', [nodo('span', {class: 'fp-work-money', text: importe(c.detallado === undefined ? null : c.detallado, '—')}),
                    nodo('small', {text: X.plural(c.filas || 0, 'fila', 'filas')})]),
                celda('Diferencia', [X.textoDeDiferencia(f.conciliacion, importe)]),
                celda('Abrir', [nodo('button', {type: 'button', class: 'btn btn-outline-secondary btn-sm', 'data-fp-aux-ver': String(l.id),
                    'aria-pressed': abierta ? 'true' : 'false', text: abierta ? 'Abierta' : 'Ver el detalle'})])
            ]));
        });
    }

    function pintarArchivos() {
        const caja = vaciar($('[data-fp-aux-archivos]'));
        const lotes = X.lotesDeAuxiliares(estado.detalle && estado.detalle.archivos);
        if (!lotes.length) return;
        caja.appendChild(nodo('h4', {class: 'aux-subtitulo', text: 'Archivos del detalle'}));
        caja.appendChild(nodo('p', {class: 'ap-nota', text: 'Detallan los saldos de la apertura: no son su respaldo ni un archivo de saldos.'}));
        caja.appendChild(nodo('ul', {class: 'fp-work-list aux-archivos'}, lotes.map(function (l) {
            return nodo('li', {'data-lote': String(l.id)}, [nodo('b', {text: l.nombre}), ' ',
                tag(l.estado, l.estado === 'aplicado' ? 'Aplicado' : (l.estado === 'vista_previa' ? 'En vista previa' : l.estado)),
                nodo('small', {text: 'Subido por ' + (l.subido_por || '—') + ' el ' + fechaHora(l.subido_en) + ' · ' + fp.formato.tamano(l.tamano)}),
                nodo('button', {type: 'button', class: 'btn btn-outline-secondary btn-sm', 'data-fp-aux-abrir-lote': String(l.id),
                    text: l.estado === 'vista_previa' ? 'Revisarlo' : 'Ver el resumen'})]);
        })));
    }

    // ------------------------------------------- la línea abierta

    function pintarLinea() {
        const seccion = $('[data-fp-aux-linea]');
        const linea = lineaAbierta();
        seccion.hidden = !linea;
        if (!linea) return;
        const c = conciliacionDe(linea.id) || {};
        const naturaleza = naturalezaAbierta();
        $('[data-fp-aux-titulo]').textContent = linea.cuenta.codigo + ' · ' + linea.cuenta.nombre + ' — ' + (NOMBRES[naturaleza] || 'sin detalle');
        const cifras = vaciar($('[data-fp-aux-cifras]'));
        [['Saldo en la apertura', importe(c.importe === undefined ? null : c.importe)], ['Ajustes', importe(c.ajustes === undefined ? null : c.ajustes, '—')],
            ['Explicado', importe(c.detallado === undefined ? null : c.detallado, '—')], ['Diferencia', X.textoDeDiferencia(c.linea_id ? c : null, importe)]]
            .forEach(function (par) { cifras.appendChild(nodo('div', {}, [nodo('span', {text: par[0]}), nodo('strong', {text: par[1]})])); });
        cifras.appendChild(nodo('div', {}, [nodo('span', {text: 'Estado'}), tag(c.estado || 'sin_detalle', X.ESTADOS_DE_CONCILIACION[c.estado] || 'Falta el detalle')]));
        if (linea.detalle_difiere) {
            cifras.appendChild(nodo('div', {class: 'aux-ancho'}, [nodo('small', {text: X.textoDetalleDifiere(linea, NOMBRES)})]));
        }
        formFiltro.elements.estado.value = estado.filtro.estado;
        formFiltro.elements.q.value = estado.filtro.q;
        pintarTabla();
        const acciones = puede();
        $('[data-fp-aux-abrir="captura"]').hidden = !acciones.agregar || !naturaleza;
        $('[data-fp-aux-abrir="importar"]').hidden = !acciones.importar || !X.importable(naturaleza);
        pintarCaptura();
        formImportar.hidden = formImportar.hidden || !acciones.importar || !X.importable(naturaleza);
        $('[data-fp-limite="auxiliares"]', formImportar).textContent = (limites.auxiliares || {}).texto || '';
        $('[data-fp-aux-columnas-esperadas]', formImportar).textContent = 'Columnas por encabezado: '
            + (X.COLUMNAS[X.grupo(naturaleza)] || []).map(function (p) { return p[1].toLowerCase(); }).join(', ')
            + '. Nada se escribe en el detalle hasta que lo revises y lo apliques.';
    }

    function pintarTabla() {
        const cuerpo = vaciar($('[data-fp-aux-cuerpo]'));
        const lista = estado.lista;
        const auxiliares = (lista && lista.auxiliares) || [];
        if (!lista) {
            cuerpo.appendChild(nodo('tr', {}, [nodo('td', {colspan: '6', text: 'Leyendo el detalle…'})]));
        } else if (!auxiliares.length) {
            cuerpo.appendChild(nodo('tr', {}, [nodo('td', {colspan: '6', text: estado.filtro.q || estado.filtro.estado !== 'vigente'
                ? 'Ningún auxiliar con ese filtro.' : 'Esta cuenta todavía no tiene detalle: escríbelo o impórtalo.'})]));
        }
        auxiliares.forEach(function (a) {
            cuerpo.appendChild(filaDelAuxiliar(a));
            if (estado.abierta && estado.abierta.id === a.id) cuerpo.appendChild(filaDeLaAccion(a, estado.abierta.accion));
        });
        paginador($('[data-fp-aux-paginas]'), lista && lista.paginacion);
    }

    function paginador(caja, paginacion) {
        vaciar(caja);
        if (!paginacion || paginacion.paginas <= 1) return;
        caja.appendChild(nodo('span', {text: 'Página ' + paginacion.pagina + ' de ' + paginacion.paginas + ' (' + paginacion.total + ')'}));
        [['Anterior', paginacion.pagina - 1, paginacion.pagina <= 1], ['Siguiente', paginacion.pagina + 1, paginacion.pagina >= paginacion.paginas]]
            .forEach(function (b) {
                caja.appendChild(nodo('button', {type: 'button', class: 'btn btn-outline-secondary btn-sm', text: b[0], disabled: b[2],
                    id: 'auxPagina' + b[0], onclick: function () { estado.filtro.pagina = b[1]; leer(); }}));
            });
    }

    function filaDelAuxiliar(a) {
        const d = X.descripcionDe(a);
        const enEstado = [tag(a.estado, a.estado === 'vigente' ? 'Vigente' : 'Anulado')];
        const vinculo = X.textoDeVinculo(a.vinculo, importe);
        if (vinculo) {
            enEstado.push(nodo('small', {'data-fp-vinculo': vinculo.estado}, [vinculo.url ? nodo('a', {href: vinculo.url, text: vinculo.texto}) : vinculo.texto]));
        }
        if (a.distinto_de_operativo) enEstado.push(nodo('small', {text: 'Declarado distinto del documento de la aplicación' + (a.nota ? ': ' + a.nota : '.')}));
        else if (a.nota) enEstado.push(nodo('small', {text: 'Nota: ' + a.nota}));
        if ((a.pendiente || []).length) {
            enEstado.push(nodo('small', {text: 'Por completar: ' + a.pendiente.map(function (c) { return X.texto(X.COMPLETABLES, c).toLowerCase(); }).join(', ')}));
        }
        if (a.inventario && a.inventario.movimiento_kardex_id) enEstado.push(nodo('small', {text: 'Saldo inicial en el kardex (movimiento ' + a.inventario.movimiento_kardex_id + ').'}));
        if (a.banco) enEstado.push(conciliacionDelBanco(a));
        if (a.estado !== 'vigente') enEstado.push(nodo('small', {text: 'Anulado por ' + (a.anulado_por || '—') + ' el ' + fechaHora(a.anulado_en) + (a.motivo_anulacion ? ': ' + a.motivo_anulacion : '')}));
        const acciones = X.accionesDelAuxiliar(funcionApertura, a);
        const botones = [['anular', 'Anular'], ['vincular', 'Vincular'], ['desvincular', 'Desvincular'], ['completar', 'Completar'],
            ['partidas', 'Partidas']].filter(function (b) { return acciones[b[0]]; }).map(function (b) {
            return nodo('button', {type: 'button', class: 'btn btn-outline-secondary btn-sm', 'data-fp-aux-accion': b[0], 'data-auxiliar': String(a.id),
                'aria-expanded': estado.abierta && estado.abierta.id === a.id && estado.abierta.accion === b[0] ? 'true' : 'false', text: b[1]});
        });
        return nodo('tr', {'data-auxiliar': String(a.id), 'data-estado': a.estado}, [
            celda('Detalle', [nodo('span', {text: d.principal}), d.secundario ? nodo('small', {text: d.secundario}) : null]),
            celda('Saldo inicial', [nodo('span', {class: 'fp-work-money', text: importe(a.saldo_inicial)})]),
            celda('Aplicado', [nodo('span', {class: 'fp-work-money', text: importe(a.aplicado)})]),
            celda('Saldo', [nodo('span', {class: 'fp-work-money', text: importe(a.saldo)})]),
            celda('Estado', enEstado),
            celda('Qué hacer', botones.length ? [nodo('div', {class: 'aux-botones'}, botones)] : [nodo('span', {class: 'ap-nota', text: '—'})])
        ]);
    }

    function conciliacionDelBanco(a) {
        const c = a.banco.conciliacion || {};
        const partidas = (a.banco.partidas || []);
        const lista = nodo('div', {class: 'aux-banco'}, [nodo('small', {text: c.estado === 'sin_extracto'
            ? 'Sin saldo del extracto: la conciliación queda pendiente.'
            : 'Extracto ' + importe(a.banco.saldo_extracto) + ' + ingresos en tránsito ' + importe(c.ingresos_en_transito) + ' − egresos pendientes '
                + importe(c.egresos_pendientes) + (c.estado === 'conciliada' ? ' = saldo en libros.' : ': diferencia ' + importe(c.diferencia) + '.')})]);
        if (partidas.length) {
            lista.appendChild(nodo('ul', {class: 'aux-partidas'}, partidas.map(function (p) {
                return nodo('li', {'data-partida': String(p.id)}, [
                    nodo('span', {text: X.texto(X.TIPOS_PARTIDA, p.tipo) + ' · ' + (p.fecha ? fecha(p.fecha) + ' · ' : '') + (p.referencia || p.descripcion || '') + ' · '}),
                    nodo('span', {class: 'fp-work-money', text: importe(p.importe)}), ' ', tag(p.estado, p.estado === 'anulada' ? 'Anulada' : 'Pendiente'),
                    p.estado !== 'anulada' && X.accionesDelAuxiliar(funcionApertura, a).partidas
                        ? nodo('button', {type: 'button', class: 'btn btn-link btn-sm', 'data-fp-aux-anular-partida': String(p.id), 'data-auxiliar': String(a.id), text: 'Anular'}) : null]);
            })));
        }
        return lista;
    }

    // ------------------------------------------- acciones sobre un auxiliar

    function entradaDe(nombre, etiqueta, id, atributos) {
        return nodo('div', {class: 'form-group'}, [nodo('label', {for: id, text: etiqueta}),
            nodo('input', Object.assign({type: 'text', class: 'form-control form-control-sm', id: id, name: nombre}, atributos || {}))]);
    }

    function botonera(texto) {
        return nodo('div', {class: 'fp-work-actions'}, [nodo('button', {type: 'submit', class: 'btn btn-primary btn-sm', text: texto}),
            nodo('button', {type: 'button', class: 'btn btn-outline-secondary btn-sm', 'data-fp-aux-cerrar-accion': '', text: 'Cancelar'})]);
    }

    function filaDeLaAccion(a, accion) {
        const id = 'aux' + accion + a.id;
        const form = nodo('form', {class: 'aux-accion', novalidate: true, 'data-fp-aux-form': accion, 'data-auxiliar': String(a.id),
            'data-partida': accion === 'anular_partida' && estado.abierta ? String(estado.abierta.partida) : null});
        if (accion === 'anular') {
            form.appendChild(entradaDe('motivo', 'Motivo para anular este auxiliar', id + 'Motivo', {maxlength: '300'}));
            form.appendChild(botonera('Anular el auxiliar'));
        } else if (accion === 'vincular') {
            const campo = a.naturaleza === 'cliente' ? 'cxc_id' : 'cxp_id';
            form.appendChild(nodo('p', {class: 'ap-nota', text: 'Vincúlalo con la cuenta por ' + (campo === 'cxc_id' ? 'cobrar' : 'pagar')
                + ' de la aplicación del mismo tercero: se seguirá cobrando o pagando por el flujo de siempre. La cuenta se identifica por su número interno; los candidatos salen al escribir el detalle o al validar la apertura.'}));
            form.appendChild(entradaDe(campo, campo === 'cxc_id' ? 'Cuenta por cobrar (número interno)' : 'Cuenta por pagar (número interno)', id + 'Cuenta',
                {inputmode: 'numeric'}));
            form.appendChild(botonera('Vincular'));
        } else if (accion === 'desvincular') {
            const duplicado = estado.duplicadoDesvincular[a.id];
            form.appendChild(entradaDe('motivo', 'Motivo para desvincularlo', id + 'Motivo', {maxlength: '300'}));
            const distinto = nodo('fieldset', {class: 'aux-distinto', 'data-fp-aux-distinto': '', hidden: !duplicado}, [
                nodo('legend', {text: 'Es otro documento'}),
                duplicado ? nodo('p', {class: 'alert alert-warning mb-2', text: duplicado.texto}) : null,
                nodo('div', {class: 'form-check'}, [nodo('input', {type: 'checkbox', class: 'form-check-input', id: id + 'Distinto', name: 'distinto_de_operativo'}),
                    nodo('label', {class: 'form-check-label', for: id + 'Distinto', text: 'Es un documento distinto del de la aplicación'
                        + (duplicado && duplicado.numero ? ' (' + duplicado.numero + ')' : '')})]),
                entradaDe('nota', 'Por qué es distinto (obligatorio)', id + 'Nota', {maxlength: '300'})]);
            form.appendChild(distinto);
            form.appendChild(botonera('Desvincular'));
        } else if (accion === 'completar') {
            (a.pendiente || []).forEach(function (campo) {
                const tipo = (X.COMPLETABLES.find(function (c) { return c[0] === campo; }) || [])[2];
                form.appendChild(entradaDe(campo, X.texto(X.COMPLETABLES, campo), id + campo,
                    tipo === 'date' ? {type: 'date'} : (tipo === 'importe' ? {inputmode: 'decimal'} : {maxlength: '49'})));
            });
            form.appendChild(nodo('p', {class: 'ap-nota', text: 'Solo se completan los datos vacíos; un cambio de un dato ya escrito o del importe es un ajuste.'}));
            form.appendChild(botonera('Completar'));
        } else if (accion === 'partidas') {
            form.appendChild(nodo('p', {class: 'ap-nota', text: 'Depósitos en tránsito y cheques pendientes de cobro al corte: explican la diferencia entre el extracto y el saldo en libros (hasta 1 000 por envío).'}));
            form.appendChild(nodo('div', {class: 'table-responsive'}, [nodo('table', {class: 'table fp-work-cards aux-tabla'}, [
                nodo('thead', {}, [nodo('tr', {}, ['Tipo', 'Sentido', 'Fecha', 'Referencia', 'Descripción', 'Importe', ''].map(function (t) {
                    return nodo('th', {scope: 'col', text: t});
                }))]), nodo('tbody', {'data-lista': 'partidas'})])]));
            form.appendChild(nodo('div', {class: 'fp-work-actions'}, [nodo('button', {type: 'button', class: 'btn btn-outline-secondary btn-sm',
                'data-fp-aux-partida-fila': '', text: 'Añadir una partida'})]));
            form.appendChild(botonera('Guardar las partidas'));
            estado.partidas = estado.partidas || [{tipo: 'deposito_transito'}];
            pintarPartidas(form);
        } else if (accion === 'anular_partida') {
            form.appendChild(entradaDe('motivo', 'Motivo para anular la partida', id + 'Motivo', {maxlength: '300'}));
            form.appendChild(botonera('Anular la partida'));
        }
        return nodo('tr', {class: 'aux-accion-fila', 'data-accion-de': String(a.id)}, [nodo('td', {colspan: '6'}, [form])]);
    }

    function pintarPartidas(form) {
        const cuerpo = vaciar($('tbody[data-lista="partidas"]', form));
        estado.partidas.forEach(function (fila, i) {
            const id = 'auxPartida' + i;
            const tipo = nodo('select', {class: 'form-control form-control-sm', id: id + 'Tipo', name: 'tipo'},
                X.TIPOS_PARTIDA.map(function (p) { return nodo('option', {value: p[0], text: p[1]}); }));
            tipo.value = fila.tipo || 'deposito_transito';
            const sentido = nodo('select', {class: 'form-control form-control-sm', id: id + 'Sentido', name: 'sentido', disabled: tipo.value !== 'otra'},
                [nodo('option', {value: '', text: 'según el tipo'})].concat(X.SENTIDOS.map(function (p) { return nodo('option', {value: p[0], text: p[1]}); })));
            sentido.value = fila.sentido || '';
            const tr = nodo('tr', {'data-fila': String(i)}, [
                celda('Tipo', [nodo('label', {class: 'sr-only', for: id + 'Tipo', text: 'Tipo de la partida ' + (i + 1)}), tipo, nodo('span', {'data-campo': 'fila'})]),
                celda('Sentido', [nodo('label', {class: 'sr-only', for: id + 'Sentido', text: 'Sentido'}), sentido]),
                celda('Fecha', [nodo('label', {class: 'sr-only', for: id + 'Fecha', text: 'Fecha'}),
                    nodo('input', {type: 'date', class: 'form-control form-control-sm', id: id + 'Fecha', name: 'fecha', value: fila.fecha || ''})]),
                celda('Referencia', [nodo('label', {class: 'sr-only', for: id + 'Referencia', text: 'Referencia'}),
                    nodo('input', {type: 'text', class: 'form-control form-control-sm', id: id + 'Referencia', name: 'referencia', maxlength: '100', value: fila.referencia || ''})]),
                celda('Descripción', [nodo('label', {class: 'sr-only', for: id + 'Descripcion', text: 'Descripción'}),
                    nodo('input', {type: 'text', class: 'form-control form-control-sm', id: id + 'Descripcion', name: 'descripcion', maxlength: '200', value: fila.descripcion || ''})]),
                celda('Importe', [nodo('label', {class: 'sr-only', for: id + 'Importe', text: 'Importe'}),
                    nodo('input', {type: 'text', class: 'form-control form-control-sm', id: id + 'Importe', name: 'importe', inputmode: 'decimal', value: fila.importe || ''})]),
                celda('Quitar', [nodo('button', {type: 'button', class: 'btn btn-outline-secondary btn-sm', 'data-fp-aux-quitar-partida': String(i), text: 'Quitar'})])
            ]);
            cuerpo.appendChild(tr);
        });
    }

    function leerPartidas(form) {
        estado.partidas = $$('tbody[data-lista="partidas"] tr[data-fila]', form).map(function (tr) {
            return {tipo: $('[name="tipo"]', tr).value, sentido: $('[name="sentido"]', tr).value, fecha: $('[name="fecha"]', tr).value,
                referencia: $('[name="referencia"]', tr).value, descripcion: $('[name="descripcion"]', tr).value, importe: $('[name="importe"]', tr).value};
        });
    }

    function abrirAccion(id, accion, partida) {
        const misma = estado.abierta && estado.abierta.id === id && estado.abierta.accion === accion && estado.abierta.partida === partida;
        estado.abierta = misma ? null : {id: id, accion: accion, partida: partida};
        if (accion === 'partidas') estado.partidas = null;
        pintarTabla();
        const form = $('[data-fp-aux-form]');
        const primero = form ? $('input:not([type="checkbox"]), select', form) : null;
        if (primero) primero.focus();
    }

    function auxiliarPorId(id) {
        return ((estado.lista && estado.lista.auxiliares) || []).find(function (a) { return a.id === id; }) || null;
    }

    function exito(texto, datos) {
        estado.abierta = null;
        estado.partidas = null;
        pintarTabla();
        fp.avisar(texto, 'exito');
        avisarCambio(datos && datos.apertura && datos.apertura.version);
    }

    async function enviarAccion(form) {
        const accion = form.dataset.fpAuxForm, id = Number(form.dataset.auxiliar);
        const a = auxiliarPorId(id);
        const campos = form.elements;
        fp.quitarErrores(form);
        if (accion === 'anular') {
            const r = await fp.enviar(X.ruta('anular', id), {version: version(), motivo: X.limpio(campos.motivo.value)});
            if (r.ok) return exito('Auxiliar anulado: se conserva con su motivo; la línea vuelve a ' + X.textoDeDiferencia(r.datos.conciliacion, importe).toLowerCase() + '.', r.datos);
            return fallo(r, form);
        }
        if (accion === 'vincular') {
            const campo = a && a.naturaleza === 'proveedor' ? 'cxp_id' : 'cxc_id';
            const valor = X.limpio(campos[campo].value);
            const cuerpo = {version: version()};
            cuerpo[campo] = /^\d+$/.test(valor) ? Number(valor) : valor;
            const r = await fp.enviar(X.ruta('vincular', id), cuerpo);
            if (r.ok) {
                exito('Auxiliar vinculado: se cobra o paga por la aplicación.', r.datos);
                (r.datos.avisos || []).forEach(function (aviso) { fp.avisar(aviso.texto, 'aviso'); });
                return;
            }
            return fallo(r, form);
        }
        if (accion === 'desvincular') {
            const cuerpo = Object.assign({version: version()}, X.cuerpoDeDesvincular({motivo: campos.motivo.value,
                distinto: !$('[data-fp-aux-distinto]', form).hidden && campos.distinto_de_operativo.checked, nota: campos.nota.value}));
            const r = await fp.enviar(X.ruta('desvincular', id), cuerpo);
            if (r.ok) {
                delete estado.duplicadoDesvincular[id];
                return exito(r.datos.auxiliar && r.datos.auxiliar.distinto_de_operativo
                    ? 'Auxiliar desvinculado y declarado distinto del documento de la aplicación: se cobra o paga por la cartera inicial.'
                    : 'Auxiliar desvinculado: ya es propio de la apertura.', r.datos);
            }
            const duplicado = X.duplicadoDeDesvincular(r);
            if (duplicado) {
                // La cuenta de la aplicación sigue existiendo (abierta o ya saldada): se ofrece declarar que es otro documento.
                const escrito = campos.motivo.value;
                estado.duplicadoDesvincular[id] = Object.assign({texto: r.texto}, duplicado);
                pintarTabla();
                const nuevo = $('[data-fp-aux-form="desvincular"]');
                nuevo.elements.motivo.value = escrito;
                nuevo.elements.distinto_de_operativo.focus();
                fp.avisar(r.texto, 'aviso');
                return;
            }
            return fallo(r, form);
        }
        if (accion === 'completar') {
            const valores = {};
            (a ? a.pendiente : []).forEach(function (campo) { valores[campo] = campos[campo] ? campos[campo].value : ''; });
            const cuerpo = Object.assign({version: version()}, X.cuerpoDeCompletar(a ? a.pendiente : [], valores));
            const r = await fp.enviar(X.ruta('completar', id), cuerpo);
            if (r.ok) return exito('Datos completados: ' + X.plural(Object.keys(r.datos.cambios || {}).length, 'campo', 'campos') + '.', r.datos);
            // `campos.vencimiento` → el campo `vencimiento` del formulario
            const errores = {};
            Object.keys(r.errores || {}).forEach(function (k) { errores[k.replace(/^campos\./, '')] = r.errores[k]; });
            return fallo(r, form, errores);
        }
        if (accion === 'partidas') {
            leerPartidas(form);
            const armado = X.cuerpoDePartidas(estado.partidas);
            const r = await fp.enviar(X.ruta('partidas', id), {version: version(), partidas: armado.partidas}, {clavero: claveros.partidas});
            if (r.ok) return exito(r.datos.repetido ? 'Esas partidas ya estaban guardadas con este mismo envío.' : 'Partidas guardadas: ' + X.plural((r.datos.partidas || []).length, 'partida', 'partidas') + '.', r.datos);
            if (r.codigo === 'clave_usada') claveros.partidas.renovar();
            return fallo(r, form, X.erroresDePartidas(r.errores, armado.posiciones));
        }
        if (accion === 'anular_partida') {
            const partida = Number(form.dataset.partida);
            const r = await fp.enviar(X.ruta('partida_anular', partida), {version: version(), motivo: X.limpio(campos.motivo.value)});
            if (r.ok) return exito('Partida anulada: se conserva con su motivo.', r.datos);
            return fallo(r, form);
        }
    }

    panel.addEventListener('click', function (evento) {
        const ver = evento.target.closest('[data-fp-aux-ver]');
        if (ver) {
            const id = Number(ver.dataset.fpAuxVer);
            if (estado.lineaId !== id) {
                estado.lineaId = id;
                estado.lista = null;
                estado.abierta = null;
                estado.captura = null;
                estado.duplicados = {};
                estado.filtro = {estado: 'vigente', q: '', pagina: 1};
                formImportar.hidden = true;
                pintar();
                leer();
            }
            const titulo = $('[data-fp-aux-titulo]');
            titulo.setAttribute('tabindex', '-1');
            titulo.focus();
            return;
        }
        if (evento.target.closest('[data-fp-aux-cerrar]')) {
            estado.lineaId = null;
            estado.lista = null;
            estado.captura = null;
            pintar();
            return;
        }
        const lote = evento.target.closest('[data-fp-aux-abrir-lote]');
        if (lote) {
            abrirLoteDe(Number(lote.dataset.fpAuxAbrirLote));
            return;
        }
        const accion = evento.target.closest('[data-fp-aux-accion]');
        if (accion) {
            abrirAccion(Number(accion.dataset.auxiliar), accion.dataset.fpAuxAccion);
            return;
        }
        const anularPartida = evento.target.closest('[data-fp-aux-anular-partida]');
        if (anularPartida) {
            abrirAccion(Number(anularPartida.dataset.auxiliar), 'anular_partida', Number(anularPartida.dataset.fpAuxAnularPartida));
            return;
        }
        if (evento.target.closest('[data-fp-aux-cerrar-accion]')) {
            estado.abierta = null;
            pintarTabla();
            return;
        }
        const formPartidas = evento.target.closest('[data-fp-aux-form="partidas"]');
        if (formPartidas && evento.target.closest('[data-fp-aux-partida-fila]')) {
            leerPartidas(formPartidas);
            estado.partidas.push({tipo: 'deposito_transito'});
            pintarPartidas(formPartidas);
            return;
        }
        const quitarPartida = evento.target.closest('[data-fp-aux-quitar-partida]');
        if (formPartidas && quitarPartida) {
            leerPartidas(formPartidas);
            estado.partidas.splice(Number(quitarPartida.dataset.fpAuxQuitarPartida), 1);
            if (!estado.partidas.length) estado.partidas.push({tipo: 'deposito_transito'});
            pintarPartidas(formPartidas);
        }
    });

    panel.addEventListener('change', function (evento) {
        const form = evento.target.closest('[data-fp-aux-form="partidas"]');
        if (form && evento.target.name === 'tipo') {
            const sentido = $('[name="sentido"]', evento.target.closest('tr'));
            sentido.disabled = evento.target.value !== 'otra';
            if (sentido.disabled) sentido.value = '';
        }
        const distinto = evento.target.closest('[data-fp-aux-form="desvincular"]');
        if (distinto && evento.target.name === 'distinto_de_operativo' && evento.target.checked) distinto.elements.nota.focus();
    });

    panel.addEventListener('submit', function (evento) {
        const form = evento.target.closest('[data-fp-aux-form]');
        if (!form) return;
        evento.preventDefault();
        fp.ocupado(form, function () { return enviarAccion(form); });
    });

    formFiltro.addEventListener('submit', function (evento) {
        evento.preventDefault();
        estado.filtro = {estado: formFiltro.elements.estado.value, q: X.limpio(formFiltro.elements.q.value), pagina: 1};
        leer();
    });

    // ------------------------------------------- escribir el detalle a mano

    function columnasDeLaCaptura(naturaleza) {
        return X.camposDe(naturaleza);
    }

    function filaVaciaDe() {
        return {};
    }

    function abrirCaptura() {
        estado.captura = [filaVaciaDe(), filaVaciaDe()];
        estado.duplicados = {};
        estado.posiciones = [];
        claveros.captura.renovar();
        formImportar.hidden = true;
        pintarCaptura(true);
        const primero = $('[data-lista="auxiliares"] tbody[data-fila] input', formCaptura);
        if (primero) primero.focus();
    }

    function leerCaptura() {
        if (!estado.captura) return;
        const naturaleza = naturalezaAbierta();
        estado.captura = $$('[data-lista="auxiliares"] tbody[data-fila]', formCaptura).map(function (grupo) {
            const i = Number(grupo.dataset.fila);
            const fila = Object.assign({}, estado.captura[i] || {});
            columnasDeLaCaptura(naturaleza).forEach(function (c) {
                const campo = $('[name="' + c[0] + '"]', grupo);
                if (campo) fila[c[0]] = campo.value;
            });
            const eleccion = $('input[name="duplicado_' + i + '"]:checked', grupo);
            const dup = estado.duplicados[i];
            if (dup && eleccion) {
                fila.cxc_id = fila.cxp_id = null;
                fila.distinto_de_operativo = eleccion.value === 'distinto';
                if (eleccion.value === 'vincular') fila[dup.campo] = dup.id;
            }
            const nota = $('[name="nota"]', grupo);
            if (nota) fila.nota = nota.value;
            return fila;
        });
    }

    function control(c, i, valor) {
        const id = 'auxCaptura' + c[0] + i;
        let campo;
        if (c[3] === 'tipo_identificacion' || c[3] === 'concepto') {
            const pares = c[3] === 'concepto' ? [['', 'Elige el concepto']].concat(X.CONCEPTOS) : X.TIPOS_IDENTIFICACION;
            campo = nodo('select', {class: 'form-control form-control-sm', id: id, name: c[0]}, pares.map(function (p) {
                return nodo('option', {value: p[0], text: p[1]});
            }));
            campo.value = valor || '';
        } else {
            const extra = {date: {type: 'date'}, importe: {inputmode: 'decimal', placeholder: '0,00'}, entero: {inputmode: 'numeric'},
                mes: {placeholder: 'AAAA-MM', maxlength: '7'}, producto: {list: 'auxProductos', autocomplete: 'off', placeholder: 'código o nombre'}}[c[3]] || {maxlength: '200'};
            campo = nodo('input', Object.assign({type: 'text', class: 'form-control form-control-sm', id: id, name: c[0], value: valor || ''}, extra));
        }
        return [nodo('label', {class: 'sr-only', for: id, text: c[2] + ' de la fila ' + (i + 1)}), campo];
    }

    function pintarCaptura(abrir) {
        const naturaleza = naturalezaAbierta();
        formCaptura.hidden = !estado.captura || !puede().agregar || !naturaleza;
        if (formCaptura.hidden) return;
        if (!abrir && formCaptura.dataset.pintada === String(estado.lineaId)) return;   // lo escrito no se rehace al releer
        formCaptura.dataset.pintada = String(estado.lineaId);
        const modo = formCaptura.elements.modo;
        vaciar(modo);
        X.MODOS.filter(function (m) { return m[0] === 'agregar' || puede().reemplazar; }).forEach(function (m) {
            modo.appendChild(nodo('option', {value: m[0], text: m[1]}));
        });
        const columnas = columnasDeLaCaptura(naturaleza);
        const cabeza = vaciar($('[data-fp-aux-cabeza]', formCaptura));
        cabeza.appendChild(nodo('tr', {}, [nodo('th', {scope: 'col', text: 'Fila'})].concat(columnas.map(function (c) {
            return nodo('th', {scope: 'col', text: c[2] + (c[4] ? ' *' : '')});
        })).concat([nodo('th', {scope: 'col'}, [nodo('span', {class: 'sr-only', text: 'Quitar'})])])));
        const tabla = $('[data-lista="auxiliares"]', formCaptura);
        $$('tbody[data-fila]', tabla).forEach(function (grupo) { tabla.removeChild(grupo); });
        estado.captura.forEach(function (fila, i) {
            // Cada fila en su propio <tbody data-fila>: así los errores de su nota (en la fila de «ya está en la aplicación»)
            // también encuentran su campo.
            const grupo = nodo('tbody', {'data-fila': String(i)});
            grupo.appendChild(nodo('tr', {}, [celda('Fila', [nodo('span', {'data-campo': 'fila', text: String(i + 1)})])]
                .concat(columnas.map(function (c) { return celda(c[2], control(c, i, fila[c[0]])); }))
                .concat([celda('Quitar', [nodo('button', {type: 'button', class: 'btn btn-outline-secondary btn-sm', 'data-fp-aux-quitar': String(i),
                    'aria-label': 'Quitar la fila ' + (i + 1), text: 'Quitar'})])])));
            const dup = estado.duplicados[i];
            if (X.grupo(naturaleza) === 'cartera' && (dup || fila.distinto_de_operativo || fila.nota)) {
                grupo.appendChild(filaDelDuplicado(i, fila, dup, columnas.length + 2));
            }
            tabla.appendChild(grupo);
        });
    }

    /* La fila de «ya está en la aplicación» (409 `auxiliar_duplica_operativo` del alta): vincular con esa cuenta o declarar
       que es otro documento, con su nota. Va como otra fila con el mismo `data-fila` (los errores `nota` la encuentran). */
    function filaDelDuplicado(i, fila, dup, ancho) {
        const elegido = fila.distinto_de_operativo ? 'distinto' : (dup && fila[dup.campo] ? 'vincular' : '');
        const hijos = [];
        if (dup) {
            hijos.push(nodo('p', {class: 'mb-1', text: 'Este documento ya está en la aplicación (' + (dup.campo === 'cxc_id' ? 'cuenta por cobrar ' : 'cuenta por pagar ')
                + dup.numero + '), con su cuenta abierta: si se escribe propio, se cobraría o pagaría dos veces.'}));
            hijos.push(nodo('div', {class: 'form-check'}, [nodo('input', {type: 'radio', class: 'form-check-input', id: 'auxDupVincular' + i, name: 'duplicado_' + i,
                value: 'vincular', checked: elegido === 'vincular'}), nodo('label', {class: 'form-check-label', for: 'auxDupVincular' + i,
                text: 'Vincular con la cuenta ' + dup.numero + ' (se sigue cobrando o pagando por la aplicación)'})]));
            hijos.push(nodo('div', {class: 'form-check'}, [nodo('input', {type: 'radio', class: 'form-check-input', id: 'auxDupDistinto' + i, name: 'duplicado_' + i,
                value: 'distinto', checked: elegido === 'distinto'}), nodo('label', {class: 'form-check-label', for: 'auxDupDistinto' + i,
                text: 'Es otro documento (se cobra o paga por la cartera inicial)'})]));
        }
        hijos.push(nodo('div', {class: 'form-group', hidden: !!dup && elegido !== 'distinto'}, [nodo('label', {for: 'auxNota' + i, text: 'Nota (por qué es distinto)'}),
            nodo('input', {type: 'text', class: 'form-control form-control-sm', id: 'auxNota' + i, name: 'nota', maxlength: '300', value: fila.nota || ''})]));
        return nodo('tr', {class: 'aux-duplicado'}, [nodo('td', {colspan: String(ancho)}, hijos)]);
    }

    let buscando = 0;
    async function buscarProductos(texto) {
        const q = X.limpio(texto);
        if (q.length < 2) return;
        const r = await fp.leer(X.ruta('productos'), {q: q});
        if (!r.ok) return;
        (r.datos.productos || []).forEach(function (p) {
            if (!estado.productos.some(function (v) { return v.id === p.id; })) estado.productos.push(p);
        });
        const lista = vaciar(document.getElementById('auxProductos'));
        (r.datos.productos || []).forEach(function (p) { lista.appendChild(nodo('option', {value: X.etiquetaDeProducto(p)})); });
    }

    formCaptura.addEventListener('input', function (evento) {
        if (evento.target.name === 'inventario_producto') {
            clearTimeout(buscando);
            const valor = evento.target.value;
            buscando = setTimeout(function () { buscarProductos(valor); }, 250);
        }
    });
    formCaptura.addEventListener('change', function (evento) {
        const m = /^duplicado_(\d+)$/.exec(evento.target.name || '');
        if (!m) return;
        leerCaptura();
        pintarCaptura(true);
        const nota = $('tbody[data-fila="' + m[1] + '"] .aux-duplicado [name="nota"]', formCaptura);
        if (nota && evento.target.value === 'distinto') nota.focus();
    });
    formCaptura.addEventListener('click', function (evento) {
        const quitar = evento.target.closest('[data-fp-aux-quitar]');
        if (quitar) {
            leerCaptura();
            const i = Number(quitar.dataset.fpAuxQuitar);
            estado.captura.splice(i, 1);
            const duplicados = {};
            Object.keys(estado.duplicados).forEach(function (k) {
                const n = Number(k);
                if (n < i) duplicados[n] = estado.duplicados[k];
                else if (n > i) duplicados[n - 1] = estado.duplicados[k];
            });
            estado.duplicados = duplicados;
            if (!estado.captura.length) estado.captura.push(filaVaciaDe());
            pintarCaptura(true);
            return;
        }
        if (evento.target.closest('[data-fp-aux-fila]')) {
            leerCaptura();
            estado.captura.push(filaVaciaDe());
            pintarCaptura(true);
            const filas = $$('[data-lista="auxiliares"] tbody[data-fila]', formCaptura);
            const primero = $('input, select', filas[filas.length - 1]);
            if (primero) primero.focus();
            return;
        }
        if (evento.target.closest('[data-fp-aux-cerrar-captura]')) {
            estado.captura = null;
            estado.duplicados = {};
            pintarCaptura();
        }
    });

    formCaptura.addEventListener('submit', function (evento) {
        evento.preventDefault();
        fp.ocupado(formCaptura, async function () {
            fp.quitarErrores(formCaptura);
            leerCaptura();
            const naturaleza = naturalezaAbierta();
            const armado = X.cuerpoDeAgregar(naturaleza, estado.captura, estado.productos);
            if (Object.keys(armado.errores).length) {
                const sueltos = fp.pintarErrores(formCaptura, armado.errores);
                fp.avisar('Revisa las filas marcadas: no se guardó nada.', 'error', {detalle: sueltos});
                return;
            }
            if (!armado.auxiliares.length) {
                fp.avisar('Escribe al menos una fila del detalle.', 'error');
                return;
            }
            estado.posiciones = armado.posiciones;
            const r = await fp.enviar(X.ruta('auxiliares', apertura().id), {version: version(), linea_id: estado.lineaId,
                modo: formCaptura.elements.modo.value || 'agregar', auxiliares: armado.auxiliares}, {clavero: claveros.captura});
            if (r.ok) {
                estado.captura = null;
                estado.duplicados = {};
                pintarCaptura();
                fp.avisar((r.datos.repetido ? 'Ese detalle ya estaba guardado con este mismo envío. ' : 'Detalle guardado: ' + X.plural(r.datos.creados || 0, 'auxiliar', 'auxiliares')
                    + (r.datos.anulados ? ' (' + X.plural(r.datos.anulados, 'anulado', 'anulados') + ' por el reemplazo)' : '') + '. ')
                    + 'La cuenta: ' + X.textoDeDiferencia(r.datos.conciliacion, importe).toLowerCase() + '.', 'exito',
                {detalle: (r.datos.avisos || []).map(function (a) { return a.texto; })});
                avisarCambio(r.datos.apertura && r.datos.apertura.version);
                return;
            }
            if (r.codigo === 'clave_usada') claveros.captura.renovar();
            if (r.codigo === 'auxiliar_duplica_operativo') {
                estado.duplicados = X.duplicadosDeLaCaptura(r.datos, armado.posiciones);
                pintarCaptura(true);
                // A la vista la primera fila marcada (la tabla se desplaza a lo ancho: su opción está a la izquierda).
                const primera = $('.aux-duplicado input[type="radio"]', formCaptura);
                if (primera) primera.focus();
                fp.avisar(r.texto, 'aviso', {detalle: ['Elige en cada fila marcada si se vincula con la cuenta de la aplicación o si es otro documento, y vuelve a guardar.']});
                return;
            }
            if (r.tipo === 'validacion') {
                fallo(r, formCaptura, X.erroresDeLaCaptura(naturaleza, r.errores, armado.posiciones));
                return;
            }
            fallo(r, formCaptura);
        });
    });

    // ------------------------------------------- importar un archivo

    formImportar.elements.archivo.addEventListener('change', function () { claveros.importar.renovar(); });
    panel.addEventListener('click', function (evento) {
        const abrir = evento.target.closest('[data-fp-aux-abrir]');
        if (!abrir) return;
        if (abrir.dataset.fpAuxAbrir === 'captura') {
            abrirCaptura();
            return;
        }
        estado.captura = null;
        pintarCaptura();
        formImportar.hidden = false;
        formImportar.elements.archivo.focus();
    });
    $('[data-fp-aux-cerrar-importar]').addEventListener('click', function () {
        formImportar.hidden = true;
        fp.quitarErrores(formImportar);
    });

    formImportar.addEventListener('submit', function (evento) {
        evento.preventDefault();
        fp.ocupado(formImportar, async function () {
            fp.quitarErrores(formImportar);
            const archivo = formImportar.elements.archivo.files[0];
            const problema = X.revisarArchivo(archivo, limites.auxiliares, limites.peticion);
            if (problema) {
                fp.pintarErrores(formImportar, {archivo: [problema]});
                fp.avisar('No se subió el archivo: ' + problema, 'error');
                return;
            }
            const r = await fp.subir(X.ruta('importar', apertura().id), {archivo: archivo, tipo: 'auxiliares', linea_id: estado.lineaId},
                {clavero: claveros.importar});
            if (r.ok) {
                formImportar.hidden = true;
                abrirLote(r.datos.lote);
                fp.avisar('Archivo leído: revisa sus filas y aplícalo. Todavía no se escribió nada en el detalle.', 'info');
                avisarCambio();   // la lista de archivos de la apertura cambió
                return;
            }
            if (r.codigo === 'clave_usada') claveros.importar.renovar();
            const errores = X.erroresDelArchivo(r);
            if (errores.archivo || r.tipo === 'validacion') {
                const sueltos = fp.pintarErrores(formImportar, errores);
                fp.avisar(r.tipo === 'grande' ? r.texto : 'No se pudo usar el archivo: ' + [].concat(errores.archivo || errores.linea_id || []).join(' '),
                    'error', {detalle: sueltos});
                return;
            }
            fallo(r, formImportar);
        });
    });

    // ------------------------------------------- el lote

    async function abrirLoteDe(id) {
        const r = await fp.leer(X.ruta('lote', id));
        if (!r.ok) {
            fp.avisarDe(r);
            return;
        }
        abrirLote(r.datos.lote);
    }

    function abrirLote(lote) {
        estado.lote = lote;
        estado.decisiones = {};
        (lote.decisiones || []).forEach(function (d) { estado.decisiones[d.fila] = {omitir: d.omitir, motivo: d.motivo}; });
        estado.columnas = null;
        estado.posicionesLote = [];
        claveros.aplicar.renovar();
        if (lote.linea_id && estado.lineaId !== lote.linea_id) {
            estado.lineaId = lote.linea_id;
            estado.lista = null;
            estado.filtro = {estado: 'vigente', q: '', pagina: 1};
            leer();
        }
        pintarLote();
        const titulo = $('#auxTituloLote');
        titulo.setAttribute('tabindex', '-1');
        titulo.focus();
    }

    function filaDelLote(fila, editable) {
        const n = fila.fila, d = estado.decisiones[n] || {};
        const datos = Object.keys(fila.datos || {}).filter(function (k) { return fila.datos[k]; }).map(function (k) {
            return X.texto(X.COLUMNAS[X.grupo(estado.lote.naturaleza)] || [], k) + ': ' + fila.datos[k];
        }).join(' · ');
        const hacer = [];
        if (editable && fila.estado !== 'valida') {
            hacer.push(nodo('div', {class: 'form-check'}, [nodo('input', {type: 'checkbox', class: 'form-check-input', id: 'auxOmitir' + n, name: 'omitir',
                checked: !!d.omitir}), nodo('label', {class: 'form-check-label', for: 'auxOmitir' + n, text: 'Omitir (fila del total, de un título…)'})]));
            if (d.omitir) {
                hacer.push(nodo('label', {class: 'sr-only', for: 'auxMotivo' + n, text: 'Motivo para omitir la fila ' + n}));
                hacer.push(nodo('input', {type: 'text', class: 'form-control form-control-sm', id: 'auxMotivo' + n, name: 'motivo', maxlength: '300',
                    value: d.motivo || '', placeholder: 'por qué se omite (obligatorio)'}));
            }
        }
        return nodo('tr', {'data-fila': String(n), 'data-estado': fila.estado}, [
            celda('Fila', [nodo('span', {'data-campo': 'fila', text: String(n)})]),
            celda('Lo que dice', [datos || '—']),
            celda('Saldo', [nodo('span', {class: 'fp-work-money', text: importe(fila.saldo_inicial, '—')})]),
            celda('Estado', [tag(fila.estado, X.ESTADOS_DE_FILA[fila.estado] || fila.estado)].concat((fila.errores || []).length
                ? [nodo('ul', {class: 'ap-errores-fila'}, fila.errores.map(function (t) { return nodo('li', {text: t}); }))] : [])),
            celda('Qué hacer', hacer.length ? hacer : [nodo('span', {class: 'ap-nota', text: fila.estado === 'valida' ? 'nada' : '—'})])
        ]);
    }

    function pintarLote() {
        const seccion = $('[data-fp-aux-lote]');
        const lote = estado.lote;
        const a = apertura();
        seccion.hidden = !lote || !a || lote.apertura_id !== a.id;
        if (seccion.hidden) return;
        const aplicado = X.aplicado(lote);
        const editable = !aplicado && puede().agregar;
        $('#auxTituloLote').textContent = aplicado ? 'Archivo del detalle aplicado' : 'Revisa el archivo antes de aplicarlo';
        $('[data-fp-aux-lote-nombre]').textContent = lote.archivo + ' · ' + fp.formato.tamano(lote.tamano) + ' · huella ' + String(lote.sha256 || '').slice(0, 12)
            + ' · ' + (NOMBRES[lote.naturaleza] || lote.naturaleza);
        const r = lote.resumen || {};
        const generales = vaciar($('[data-fp-aux-lote-generales]'));
        const avisos = (r.errores_generales || []).concat(r.faltan_columnas || []);
        generales.hidden = !avisos.length;
        avisos.forEach(function (t) { generales.appendChild(nodo('p', {class: 'mb-0', text: t})); });
        $('[data-fp-aux-lote-resumen]').textContent = X.textoDelLote(lote, fechaHora, importe);
        const columnas = vaciar($('[data-fp-aux-columnas]'));
        const elegidas = estado.columnas || lote.columnas || {};
        (lote.columnas_posibles || []).forEach(function (campo) {
            const id = 'auxColumna' + campo;
            const select = nodo('select', {class: 'form-control form-control-sm', id: id, name: 'columnas.' + campo, 'data-columna': campo, disabled: !editable},
                [nodo('option', {value: '', text: '(ninguna)'})].concat((lote.encabezados || []).map(function (e) { return nodo('option', {value: e, text: e}); })));
            select.value = elegidas[campo] || '';
            columnas.appendChild(nodo('div', {class: 'form-group'}, [nodo('label', {for: id,
                text: X.texto(X.COLUMNAS[X.grupo(lote.naturaleza)] || [], campo) + ((lote.obligatorias || []).indexOf(campo) !== -1 ? ' *' : '')}), select]));
        });
        $('[data-campo="columnas"]', formAplicar).hidden = aplicado;
        const cuerpo = vaciar($('tbody[data-lista="filas"]', formAplicar));
        (lote.filas || []).concat(lote.validas_muestra || []).forEach(function (fila) { cuerpo.appendChild(filaDelLote(fila, editable)); });
        if (!(lote.filas || []).length && !(lote.validas_muestra || []).length) {
            cuerpo.appendChild(nodo('tr', {}, [nodo('td', {colspan: '5', text: aplicado ? 'Ninguna fila se omitió.' : 'El archivo no trae filas.'})]));
        }
        const modo = formAplicar.elements.modo;
        vaciar(modo);
        X.MODOS.filter(function (m) { return m[0] === 'agregar' || puede().reemplazar; }).forEach(function (m) {
            modo.appendChild(nodo('option', {value: m[0], text: m[1]}));
        });
        if (puede().reemplazar && r.en_la_linea) modo.value = 'reemplazar';
        $('[data-fp-aux-modo-lote]', formAplicar).hidden = !editable;
        $('button[type="submit"]', formAplicar).hidden = !editable;
    }

    formAplicar.addEventListener('change', function (evento) {
        const campo = evento.target;
        if (campo.dataset.columna) {
            estado.columnas = Object.assign({}, estado.columnas || estado.lote.columnas || {});
            estado.columnas[campo.dataset.columna] = campo.value || null;
            fp.avisar('Las columnas elegidas se aplican al aplicar el archivo: si alguna fila no se puede leer con ellas, se marca entonces.', 'info');
            return;
        }
        const tr = campo.closest('tr[data-fila]');
        if (!tr || campo.name !== 'omitir') return;
        const n = Number(tr.dataset.fila);
        estado.decisiones[n] = Object.assign({}, estado.decisiones[n] || {}, {omitir: campo.checked});
        leerMotivos();
        pintarLote();
        const motivo = $('tr[data-fila="' + n + '"] [name="motivo"]', formAplicar);
        if (motivo) motivo.focus();
    });
    formAplicar.addEventListener('input', function (evento) {
        const tr = evento.target.closest('tr[data-fila]');
        if (tr && evento.target.name === 'motivo') {
            const n = Number(tr.dataset.fila);
            estado.decisiones[n] = Object.assign({}, estado.decisiones[n] || {}, {motivo: evento.target.value});
        }
    });

    function leerMotivos() {
        $$('tbody[data-lista="filas"] tr[data-fila]', formAplicar).forEach(function (tr) {
            const motivo = $('[name="motivo"]', tr);
            if (motivo) estado.decisiones[tr.dataset.fila] = Object.assign({}, estado.decisiones[tr.dataset.fila] || {}, {motivo: motivo.value});
        });
    }

    $('[data-fp-aux-cerrar-lote]').addEventListener('click', function () {
        estado.lote = null;
        pintarLote();
    });

    formAplicar.addEventListener('submit', function (evento) {
        evento.preventDefault();
        fp.ocupado(formAplicar, async function () {
            fp.quitarErrores(formAplicar);
            leerMotivos();
            const lote = estado.lote;
            const armado = X.decisionesDelLote(estado.decisiones);
            estado.posicionesLote = armado.posiciones;
            const cuerpo = {version: version(), lote_id: lote.id, linea_id: lote.linea_id, modo: formAplicar.elements.modo.value || 'agregar',
                decisiones: armado.decisiones};
            const columnas = estado.columnas ? X.columnasCambiadas(lote, estado.columnas) : null;
            if (columnas) cuerpo.columnas = columnas;
            const r = await fp.enviar(X.ruta('auxiliares', apertura().id), cuerpo, {clavero: claveros.aplicar});
            if (r.ok) {
                fp.avisar('Archivo aplicado: ' + X.plural(r.datos.creados || 0, 'auxiliar creado', 'auxiliares creados')
                    + (r.datos.anulados ? ', ' + X.plural(r.datos.anulados, 'anulado', 'anulados') + ' por el reemplazo' : '')
                    + '. La cuenta: ' + X.textoDeDiferencia(r.datos.conciliacion, importe).toLowerCase() + '.', 'exito');
                estado.version = (r.datos.apertura && r.datos.apertura.version) || estado.version;
                await abrirLoteDe(lote.id);   // el resumen guardado al aplicar
                avisarCambio();
                return;
            }
            if (r.codigo === 'clave_usada') claveros.aplicar.renovar();
            if (r.codigo === 'lote_aplicado') {
                fp.avisar(r.texto, 'aviso');
                await abrirLoteDe(lote.id);
                return;
            }
            if (r.codigo === 'auxiliar_duplica_operativo' && r.datos) {
                fp.avisar(r.texto, 'error', {detalle: (r.datos.documentos || []).map(function (d) {
                    return 'Fila ' + d.posicion + ': ya está en la aplicación (' + (d.cxc_id !== undefined ? 'cuenta por cobrar ' : 'cuenta por pagar ') + d.numero
                        + '). Omítela aquí y escríbela a mano para vincularla o declararla distinta.';
                })});
                return;
            }
            if (r.tipo === 'validacion' || (r.tipo === 'no_existe' && Object.keys(r.errores || {}).length)) {
                const errores = X.erroresDelLote(r.errores, armado.posiciones);
                const sueltos = fp.pintarErrores(formAplicar, errores);
                fp.avisar((r.texto || 'Revisa los datos marcados.') + ' No se escribió nada en el detalle: corrige las filas marcadas (omítelas con su motivo) o el archivo.',
                    'error', {detalle: sueltos});
                return;
            }
            fallo(r, formAplicar);
        });
    });

    // ---------------------------------------------------------------- arranque

    $$('select[name="estado"]', formFiltro).forEach(function (select) {
        X.ESTADOS_LISTA.forEach(function (p) { select.appendChild(nodo('option', {value: p[0], text: p[1]})); });
    });
    if (raiz.fpEstado) alCambiarLaApertura(raiz.fpEstado);   // lo que apertura.js publicó antes de que este guion cargara
    raiz.addEventListener('fp-apertura:estado', function (evento) { alCambiarLaApertura(evento.detail); });
}());
