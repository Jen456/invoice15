/* «Apertura contable» (recorrido contable, paquete U2): el asistente de la apertura conectado a la API real del corte 1
   (C6-A §6.6) con el diseño aprobado de entregas/facturaporaqui/propuestas/apertura-contable/.

   Pasos (`?paso=`): elegir (modalidad, corte o rango del historial, fuente) → saldos (importar el balance, revisar y
   corregir por fila, o escribirlos; las líneas; el encabezado y las declaraciones) → auxiliares (el detalle de los
   saldos: lo pinta U4 en #fpAperturaAuxiliares; aquí, la cobertura por ámbito) → revisar (validar, respaldos, enviar,
   devolver, confirmar con respaldo o con la excepción expresa, descartar) → resultado (asiento inicial, enlaces al diario,
   al mayor y al balance, la excepción si la hubo y la historia).

   API que consume (bajo /contabilidad/api/; FpApertura.RUTAS): GET, POST apertura/ · GET, PATCH apertura/<id>/ ·
   GET apertura/<id>/lineas/ · POST apertura/<id>/importar/ · POST apertura/<id>/mapear/ · POST apertura/<id>/respaldos/ ·
   GET apertura/respaldos/<id>/descargar/ · POST apertura/respaldos/<id>/anular/ · POST apertura/<id>/validar/, enviar/,
   devolver/, confirmar/ y descartar/ · GET cuentas/ (las cuentas para elegir).

   Todo lo común sale de window.FpContable (static/contabilidad/js/api.js): empresa en la consulta y en el cuerpo, CSRF,
   archivos, respuestas que no son JSON (413, sesión caducada, CSRF), 409, errores por campo, claves de envío y formato de
   importes y fechas. Aquí no se llama a fetch ni se vuelve a escribir nada de eso. La lógica sin DOM está en
   apertura_comun.js (window.FpApertura). Las acciones se pintan solo si el rol (`fp.pagina.funciones.apertura.acciones`)
   y la apertura (`capacidades`) las permiten: con Consulta o con el plan vencido, todo es lectura.

   Desde la ola 3 (paquete U4, dueño del asistente): lo que el servidor unido ya da y U2 no pintaba, con la lógica sin DOM
   de auxiliares_comun.js (window.FpAuxiliares): las tablas de productos de las advertencias y bloqueos del inventario (P2;
   «Anular en el kardex» solo para los movimientos que no son de otra apertura), las cuentas de control con lo que falta o
   sobra de la cobertura y de los bloqueos (P3), «la cuenta declara hoy» en las líneas de una apertura confirmada y el
   evento del cambio de auxiliar en la historia (P8), vincular desde el bloqueo `auxiliar_duplica_operativo` (P1), el
   interruptor de la guarda de la importación (P7) y el detalle del kardex y de los auxiliares del evento `confirmada`. */
(function () {
    'use strict';
    const fp = window.FpContable;
    const A = window.FpApertura;
    const X = window.FpAuxiliares || null;   // auxiliares_comun.js (U4): sin él, el asistente pinta lo de siempre
    const raiz = document.getElementById('fpApertura');
    if (!fp || !raiz || !A) return;
    const panelAuxiliares = document.getElementById('fpAperturaAuxiliares');
    const $ = function (selector, base) { return (base || raiz).querySelector(selector); };
    const $$ = function (selector, base) { return Array.prototype.slice.call((base || raiz).querySelectorAll(selector)); };
    const nodo = fp.nodo, importe = fp.formato.importe, fecha = fp.formato.fecha, fechaHora = fp.formato.fechaHora;
    const funcion = (fp.pagina.funciones || {}).apertura || {};
    const funciones = fp.pagina.funciones || {};
    const limites = fp.pagina.limites || {};
    const POR_PAGINA_LINEAS = 100, POR_PAGINA_LOTE = 100, POR_PAGINA_API = 500;

    const estado = {
        datos: null,          // GET apertura/
        detalle: null,        // GET apertura/<id>/ (archivos, historial, capacidades)
        lineas: [],           // GET apertura/<id>/lineas/ (todas, también las retiradas)
        paso: null,
        lote: null,           // el lote en revisión (POST importar/ o GET importar/<lote>/)
        decisiones: {},       // {fila: {...}}: lo decidido por fila en la pantalla, hasta que mapear termina bien
        columnas: null,       // columnas elegidas en la pantalla (null = las del lote)
        erroresLote: {},      // errores de la última vez que se mapeó desde el lote, ya en `filas.<n>.<campo>`
        verFilas: 'corregir',
        paginaLote: 1,
        paginaLineas: 1,
        captura: null,        // filas de la captura directa abierta, o null
        validacion: null,     // la última respuesta de validar (o el cuerpo de un 409 de enviar o confirmar)
        cuentas: null,        // GET cuentas/ (para elegir la cuenta de una fila)
        aceptadas: [],        // ids de las líneas incompletas que se marcaron para aceptar (sobreviven a volver a pintar)
        resaltadas: []        // ids de las líneas de los bloqueos
    };
    const claveros = {crear: fp.clavero(fp.pagina.clave_sugerida), importar: fp.clavero(), respaldo: fp.clavero(),
        confirmar: fp.clavero()};

    /* Contrato con apertura_auxiliares.js (U4; puntos-de-extension.md §8). Cada vez que se lee o cambia la apertura:
       publicarEstado({apertura, lineas, capacidades, paso}) con lo que devolvió la API (`apertura` null si la empresa no
       tiene). Guarda el último en `raiz.fpEstado` ANTES de emitir: los dos guiones van con defer y la primera respuesta
       de la API puede llegar antes de que apertura_auxiliares.js empiece a escuchar; al arrancar, pinta ese. Al recibir
       `fp-apertura:cambio` (`detail = {apertura_id}`), volver a leer la apertura y sus líneas y publicar otra vez. */
    function publicarEstado(detalle) {
        raiz.fpEstado = detalle;
        raiz.dispatchEvent(new CustomEvent('fp-apertura:estado', {detail: detalle}));
    }

    /* El estado que recibe U4: lo del contrato (`apertura`, `lineas` —todas, con las retiradas marcadas `retirada: true`—,
       `capacidades` de GET apertura/ y `paso`) y, además, `configuracion`, `vigente`, `cobertura` y `archivos`. */
    function publicar() {
        const datos = estado.datos || {};
        publicarEstado({apertura: datos.apertura || null, lineas: estado.lineas, capacidades: datos.capacidades || {},
            paso: estado.paso, configuracion: datos.configuracion || null, vigente: datos.vigente || null,
            cobertura: datos.cobertura || null, archivos: (estado.detalle && estado.detalle.archivos) || []});
    }

    /* Cuántas lecturas y validaciones terminaron (`data-fp-lecturas`, `data-fp-validaciones` en #fpApertura): así quien
       prueba la pantalla en un navegador sabe cuándo terminó de pintarse después de un envío. */
    function contar(nombre) {
        raiz.dataset[nombre] = String((Number(raiz.dataset[nombre]) || 0) + 1);
    }

    function apertura() {
        return estado.datos ? estado.datos.apertura : null;
    }

    function configuracion() {
        return estado.datos ? estado.datos.configuracion : null;
    }

    /* Las funciones del contrato de capacidades como están ahora (`acceso` de GET apertura/, que cambia al confirmar o al
       vencer el plan) o, antes de leerlo, las que trajo la página. */
    function funcionesVivas() {
        return (estado.datos && estado.datos.acceso && estado.datos.acceso.funciones) || funciones;
    }

    function puede() {
        return A.acciones(funcionesVivas().apertura || funcion, estado.datos ? estado.datos.capacidades : {});
    }

    function vaciar(elemento) {
        while (elemento && elemento.firstChild) elemento.removeChild(elemento.firstChild);
        return elemento;
    }

    function tag(estadoDe, textoDe) {
        return nodo('span', {class: 'fp-work-tag', 'data-state': A.TONO[estadoDe] || null, text: textoDe});
    }

    function valoresDe(formulario) {
        const valores = {};
        Array.prototype.forEach.call(formulario.elements, function (campo) {
            if (!campo.name || campo.disabled) return;
            if (campo.type === 'checkbox') valores[campo.name] = campo.checked;
            else if (campo.type === 'radio') { if (campo.checked) valores[campo.name] = campo.value; }
            else if (campo.type !== 'file' && campo.type !== 'submit' && campo.type !== 'button') valores[campo.name] = campo.value;
        });
        return valores;
    }

    function llenarOpciones(select, pares, elegido) {
        vaciar(select);
        pares.forEach(function (par) { select.appendChild(nodo('option', {value: par[0], text: par[1]})); });
        if (elegido !== undefined && elegido !== null) select.value = elegido;
    }

    const OPCIONES = {fuentes: [['', 'Elige la fuente']].concat(A.FUENTES), resultados: A.RESULTADOS, inventario: A.MODOS_INVENTARIO};
    $$('select[data-fp-opciones]').forEach(function (select) { llenarOpciones(select, OPCIONES[select.dataset.fpOpciones]); });

    // ---------------------------------------------------------------- respuestas que no son un éxito

    /* Un mensaje arriba con un botón propio (la caja la pinta fp.avisar). */
    function avisarCon(texto, tipo, boton, detalle) {
        const caja = fp.avisar(texto, tipo, {detalle: detalle});
        if (caja && boton) {
            caja.appendChild(nodo('button', {type: 'button', class: 'btn btn-outline-secondary d-block mt-2', text: boton.texto,
                onclick: boton.accion}));
        }
        return caja;
    }

    function enlaceDeFalta(falta) {
        const url = falta.url || (falta.codigo === 'plan_cuentas_vacio' ? fp.paginaUrl('cuentas') : null);
        return url ? nodo('a', {href: url, text: falta.texto}) : nodo('span', {text: falta.texto});
    }

    /* Lo que hace la pantalla con una respuesta que no fue un éxito, en el formulario `contenedor` (sus errores de campo
       se pintan junto a cada campo y lo escrito se conserva). `opciones.errores`: los errores ya traducidos. */
    function fallo(r, contenedor, opciones) {
        const o = opciones || {};
        if (r.tipo === 'validacion' || (r.tipo === 'no_existe' && Object.keys(r.errores || {}).length)) {
            const errores = o.errores || r.errores;
            const sueltos = contenedor ? fp.pintarErrores(contenedor, errores)
                : Object.keys(errores).map(function (k) { return [].concat(errores[k]).join(' '); });
            fp.avisar(r.texto || 'Revisa los datos marcados.', 'error', {detalle: (o.detalle || []).concat(sueltos)});
            return;
        }
        if (r.tipo === 'datos') {
            const caja = fp.avisar(r.texto, 'error');
            if (caja) caja.appendChild(nodo('ul', {class: 'mb-0 mt-2'}, ((r.datos && r.datos.faltan) || []).map(function (f) {
                return nodo('li', {}, [enlaceDeFalta(f)]);
            })));
            return;
        }
        if (r.tipo === 'version') {
            avisarCon(r.texto, 'aviso', {texto: 'Ver cómo quedó', accion: function () { cargar(); }});
            return;
        }
        if (r.tipo === 'estado') {
            fp.avisar(r.texto, 'aviso');
            cargar();
            return;
        }
        if (r.tipo === 'reintentar') {
            fp.avisar(r.texto + ' Pulsa otra vez el mismo botón: se repite el mismo envío, sin duplicar nada.', 'aviso');
            return;
        }
        if (r.tipo === 'conflicto' && r.datos && Array.isArray(r.datos.bloqueos)) {
            estado.validacion = Object.assign({}, r.datos, {deVersion: (apertura() || {}).version});
            pintarValidacion();
            fp.avisar(r.texto, 'error', {detalle: o.detalle});
            return;
        }
        if (r.codigo === 'rango_solapado' && r.datos) {
            fp.avisar(r.texto, 'error', {detalle: [A.plural(r.datos.asientos || 0, 'asiento', 'asientos') + ' y '
                + A.plural(r.datos.aplicaciones || 0, 'aplicación', 'aplicaciones') + ' desde el '
                + fecha(r.datos.primera_fecha, '—') + '.']});
            return;
        }
        fp.avisarDe(r, {detalle: o.detalle});
    }

    // ---------------------------------------------------------------- leer

    async function leerLineas(id) {
        let pagina = 1, todas = [];
        for (;;) {
            const r = await fp.leer(A.ruta('lineas', id), {pagina: pagina, por_pagina: POR_PAGINA_API});
            if (!r.ok) return {ok: false, respuesta: r, lineas: todas};
            todas = todas.concat(r.datos.lineas || []);
            const paginas = (r.datos.paginacion || {}).paginas || 1;
            if (pagina >= paginas) return {ok: true, lineas: todas};
            pagina++;
        }
    }

    async function cargar(paso) {
        const r = await fp.leer(A.ruta('apertura'));
        const cargando = $('[data-fp-cargando]');
        cargando.hidden = true;
        if (!r.ok) {
            fallo(r);
            if (!estado.datos) {
                cargando.textContent = 'No se pudo leer la apertura de la empresa: ' + r.texto;
                cargando.hidden = false;
            }
            contar('fpLecturas');
            return false;
        }
        estado.datos = r.datos;
        estado.detalle = null;
        estado.lineas = [];
        const actual = r.datos.apertura;
        if (actual) {
            const respuestas = await Promise.all([fp.leer(A.ruta('detalle', actual.id)), leerLineas(actual.id)]);
            if (!respuestas[0].ok) fallo(respuestas[0]);
            else estado.detalle = respuestas[0].datos;
            if (!respuestas[1].ok) fallo(respuestas[1].respuesta);
            estado.lineas = respuestas[1].lineas;
        }
        if (estado.validacion && (!actual || estado.validacion.deVersion !== actual.version)) estado.validacion = null;
        pintarTodo();
        irA(paso || A.pasoInicial(r.datos, estado.paso || pasoPedido()), {sinFoco: true, url: estado.paso !== null || !!pasoPedido()});
        contar('fpLecturas');
        return true;
    }

    function pasoPedido() {
        try {
            return new URLSearchParams(window.location.search).get('paso');
        } catch (_) {
            return null;
        }
    }

    /* La lista de cuentas para elegir (GET cuentas/), leída una vez; `otraVez` la vuelve a leer (una cuenta escrita que no
       está en la lista pudo crearse, activarse o pasar a ser de movimiento en otra pestaña: REV-U2-6). Mientras tanto, y si
       esa lectura falla, sigue valiendo la que había. */
    async function cuentas(otraVez) {
        if (estado.cuentas && !otraVez) return estado.cuentas;
        const r = await fp.leer(A.ruta('cuentas'));
        if (!r.ok) {
            fallo(r);
            return estado.cuentas || [];
        }
        estado.cuentas = r.datos.cuentas || [];
        const lista = $('#apCuentas', document);
        vaciar(lista);
        A.cuentasElegibles(estado.cuentas).forEach(function (c) { lista.appendChild(nodo('option', {value: A.etiquetaDeCuenta(c)})); });
        return estado.cuentas;
    }

    function cuentaPorId(id) {
        return (estado.cuentas || []).find(function (c) { return c.id === id; }) || null;
    }

    // ---------------------------------------------------------------- pasos

    function irA(paso, opciones) {
        const o = opciones || {};
        const disponibles = A.pasosDisponibles(estado.datos);
        if (!disponibles[paso]) paso = A.pasoInicial(estado.datos);
        estado.paso = paso;
        $$('[data-panel]').forEach(function (panel) { panel.hidden = panel.dataset.panel !== paso; });
        $$('[data-fp-pasos] [data-paso]').forEach(function (boton) {
            boton.disabled = !disponibles[boton.dataset.paso];
            if (boton.dataset.paso === paso) boton.setAttribute('aria-current', 'step');
            else boton.removeAttribute('aria-current');
        });
        if (panelAuxiliares) panelAuxiliares.hidden = paso !== 'auxiliares' || !apertura();
        if (o.url !== false) {
            try {
                const consulta = new URLSearchParams(window.location.search);
                consulta.set('paso', paso);
                window.history.replaceState(null, '', window.location.pathname + '?' + consulta.toString());
            } catch (_) { /* sin historial: no importa */ }
        }
        if (paso === 'revisar' && !estado.validacion && puede().validar) validar();
        if (!o.sinFoco) {
            const titulo = $('[data-panel="' + paso + '"] h2');
            if (titulo) {
                titulo.setAttribute('tabindex', '-1');
                titulo.focus();
            }
        }
        publicar();
    }

    $$('[data-fp-pasos] [data-paso]').forEach(function (boton) {
        boton.addEventListener('click', function () { irA(boton.dataset.paso, {url: true}); });
    });
    raiz.addEventListener('click', function (evento) {
        const destino = evento.target.closest('[data-ir]');
        if (destino && raiz.contains(destino)) irA(destino.dataset.ir, {url: true});
    });
    // U4 cambió un auxiliar: volver a leer y publicar otra vez.
    raiz.addEventListener('fp-apertura:cambio', function () { cargar(estado.paso); });

    // ---------------------------------------------------------------- todo

    function pintarTodo() {
        pintarCabecera();
        pintarElegir();
        pintarSaldos();
        pintarAuxiliares();
        pintarRevisar();
        pintarResultado();
    }

    function dato(dt, dd) {
        return [nodo('dt', {text: dt}), nodo('dd', {text: dd})];
    }

    function pintarCabecera() {
        const caja = vaciar($('[data-fp-cabecera]'));
        const actual = apertura(), config = configuracion();
        caja.hidden = false;
        const estadoTexto = actual ? A.ESTADOS[actual.estado] || actual.estado : 'Apertura pendiente';
        const lista = nodo('dl', {class: 'ap-datos'});
        const filas = [];
        if (config) {
            filas.push(dato('Modalidad', A.texto(A.MODALIDADES, config.modalidad)));
            filas.push(dato('Fecha de corte', fecha(config.fecha_corte, '—')));
            if (config.modalidad === 'historial') {
                filas.push(dato('Historial', fecha(config.historial_desde, '—') + ' a ' + fecha(config.historial_hasta, '—')));
            }
            filas.push(dato('Operaciones nuevas desde', fecha(config.operaciones_desde, '—')));
        } else {
            filas.push(dato('Inicio contable', 'sin configurar'));
        }
        if (actual) filas.push(dato('Fuente', A.texto(A.FUENTES, actual.fuente)));
        filas.forEach(function (par) { par.forEach(function (n) { lista.appendChild(n); }); });
        caja.appendChild(tag(actual ? actual.estado : 'pendiente', estadoTexto));
        caja.appendChild(lista);
    }

    // ---------------------------------------------------------------- 1 · elegir

    const formCrear = $('[data-fp-crear]');

    function modalidadElegida() {
        const marcada = $('input[name="modalidad"]:checked', formCrear);
        return marcada ? marcada.value : 'saldos';
    }

    function alCambiarCrear() {
        const modalidad = modalidadElegida();
        $$('[data-solo]', formCrear).forEach(function (n) { n.hidden = n.dataset.solo !== modalidad; });
        $$('.ap-opcion', formCrear).forEach(function (n) { n.classList.toggle('ap-elegida', n.dataset.opcion === modalidad); });
        const fuente = formCrear.elements.fuente.value;
        $$('[data-solo-fuente]', formCrear).forEach(function (n) { n.hidden = n.dataset.soloFuente !== fuente; });
        if (fuente !== 'inicio_actividades') formCrear.elements.sin_saldos.checked = false;
        const valores = valoresDe(formCrear);
        const desde = A.operacionesDesde(modalidad, valores);
        $('[data-fp-operaciones]', formCrear).textContent = desde ? fecha(desde) : 'elige la fecha';
    }
    formCrear.addEventListener('change', alCambiarCrear);
    formCrear.addEventListener('input', alCambiarCrear);

    formCrear.addEventListener('submit', function (evento) {
        evento.preventDefault();
        fp.ocupado(formCrear, async function () {
            fp.quitarErrores(formCrear);
            const cuerpo = A.cuerpoDeCrear(valoresDe(formCrear));
            const r = await fp.enviar(A.ruta('apertura'), cuerpo, {clavero: claveros.crear});
            if (r.ok) {
                fp.avisar(r.datos.repetido ? 'La apertura ya estaba creada con este mismo envío.' : 'Apertura creada en borrador. Ahora carga los saldos al corte.', 'exito');
                await cargar(r.datos.apertura && r.datos.apertura.sin_saldos ? 'revisar' : 'saldos');
                return;
            }
            if (r.codigo === 'apertura_existente') {
                avisarCon(r.texto, 'aviso', {texto: 'Continuar con la que ya existe', accion: function () { cargar(); }});
                return;
            }
            if (r.codigo === 'apertura_confirmada') {
                fp.avisar(r.texto, 'aviso');
                cargar();
                return;
            }
            if (r.codigo === 'clave_usada') claveros.crear.renovar();
            fallo(r, formCrear);
        });
    });

    function pintarElegir() {
        const actual = apertura(), config = configuracion();
        const caja = vaciar($('[data-fp-configurada]'));
        const acciones = puede();
        formCrear.hidden = !!actual || !acciones.crear;
        caja.hidden = !actual && acciones.crear;
        alCambiarCrear();
        if (!actual) {
            if (!acciones.crear) {
                caja.appendChild(nodo('p', {class: 'fp-work-empty', text: 'La empresa todavía no configuró su inicio contable. '
                    + ((funcionesVivas().apertura || funcion).estado === 'disponible' ? 'Tu perfil solo puede consultarlo.'
                        : ((funcionesVivas().apertura || funcion).texto || ''))}));
            }
            return;
        }
        const enPreparacion = actual.estado === 'borrador' || actual.estado === 'en_revision';
        caja.appendChild(nodo('div', {class: 'ap-tarjeta'}, [
            nodo('h3', {text: enPreparacion ? 'Ya hay una apertura en preparación' : 'La apertura está confirmada'}),
            nodo('p', {text: A.texto(A.MODALIDADES, config && config.modalidad) + ', con corte al ' + fecha(actual.fecha_corte)
                + ' y operaciones nuevas desde el ' + fecha(config && config.operaciones_desde, '—') + '. Fuente: '
                + A.texto(A.FUENTES, actual.fuente) + (actual.fuente_detalle ? ' (' + actual.fuente_detalle + ')' : '') + '.'}),
            nodo('p', {class: 'ap-nota', text: enPreparacion
                ? 'La fecha de corte y la fuente se cambian en el paso 2 mientras está en borrador. Para cambiar de modalidad, descarta esta apertura (paso 4) y crea otra.'
                : 'La configuración solo cambia sustituyendo la apertura confirmada: eso conserva la historia y no está en esta pantalla.'}),
            nodo('div', {class: 'fp-work-actions'}, [nodo('button', {type: 'button', class: 'btn btn-primary',
                'data-ir': enPreparacion ? A.pasoInicial(estado.datos) : 'resultado', text: 'Continuar'})])
        ]));
    }

    // ---------------------------------------------------------------- 2 · saldos

    const formImportar = $('[data-fp-importar]');
    const formMapear = $('[data-fp-mapear]');
    const formCapturar = $('[data-fp-capturar]');
    const formEncabezado = $('[data-fp-encabezado]');

    function cifra(etiqueta, valor, extra) {
        return nodo('div', {}, [nodo('span', {text: etiqueta}), nodo('strong', {text: valor}), extra || null]);
    }

    function pintarSaldos() {
        const actual = apertura(), config = configuracion();
        if (!actual) return;
        const acciones = puede();
        $('[data-fp-fuente]').textContent = 'Fuente: ' + A.texto(A.FUENTES, actual.fuente) + (actual.fuente_detalle ? ' · ' + actual.fuente_detalle : '');
        const historial = $('[data-fp-aviso-historial]');
        vaciar(historial);
        historial.hidden = !config || config.modalidad !== 'historial';
        if (!historial.hidden) {
            const pendiente = (((estado.datos.cobertura || {}).contabilidad || {}).causas_detalle || [])
                .find(function (c) { return c.codigo === 'saldo_anterior_sin_confirmar'; });
            historial.appendChild(nodo('p', {class: 'mb-1', text: 'Reconstrucción histórica del ' + fecha(config.historial_desde) + ' al '
                + fecha(config.historial_hasta) + ': esta apertura es el saldo anterior al historial, con corte al ' + fecha(config.fecha_corte)
                + '. Los asientos del rango se registran después (a mano o con el motor de reglas) y los documentos del rango se destinan uno a uno, sin duplicar ventas, compras, cartera ni inventario.'}));
            if (pendiente) historial.appendChild(nodo('p', {class: 'mb-1', text: pendiente.texto}));
            const deHistorico = funcionesVivas().historico || funciones.historico || {};
            historial.appendChild(deHistorico.estado === 'disponible'
                ? nodo('a', {href: fp.paginaUrl('historico'), text: 'Documentos anteriores al corte'})
                : nodo('p', {class: 'mb-0 ap-nota', text: 'Documentos anteriores al corte: ' + (deHistorico.texto || 'no disponible.')}));
        }
        const cifras = vaciar($('[data-fp-cifras]'));
        const pendientes = actual.pendientes || {};
        const notas = [];
        if (pendientes.sin_cuenta) notas.push(A.plural(pendientes.sin_cuenta, 'línea sin cuenta', 'líneas sin cuenta'));
        if (pendientes.importe_pendiente) notas.push(A.plural(pendientes.importe_pendiente, 'importe pendiente', 'importes pendientes'));
        if (pendientes.de_grupo) notas.push(A.plural(pendientes.de_grupo, 'cuenta de grupo', 'cuentas de grupo'));
        if (pendientes.sin_clase) notas.push(A.plural(pendientes.sin_clase, 'cuenta sin clase', 'cuentas sin clase'));
        cifras.appendChild(cifra('Debe', importe(actual.debe)));
        cifras.appendChild(cifra('Haber', importe(actual.haber)));
        cifras.appendChild(cifra('Diferencia', importe(actual.diferencia)));
        cifras.appendChild(cifra('Estado', A.ESTADOS[actual.estado] || actual.estado, notas.length ? nodo('small', {text: notas.join(' · ')}) : null));
        $('[data-fp-cargar]').hidden = !acciones.importar || actual.sin_saldos;
        $('[data-fp-limite="tabla"]').textContent = (limites.tabla || {}).texto || '';
        if (actual.sin_saldos) {
            cifras.appendChild(nodo('div', {class: 'ap-ancho'}, [nodo('span', {text: 'Sin saldos'}),
                nodo('small', {text: 'Inicio de actividades: la apertura no lleva líneas y se confirma sin asiento. Revísala en el paso 4.'})]));
        }
        pintarLotePendiente();
        pintarLote();
        pintarCaptura();
        pintarLineas();
        pintarEncabezado();
    }

    /* Un archivo de saldos subido y todavía sin llevar a la apertura (se salió de la página entre tanto): se puede volver
       a revisar con GET apertura/importar/<lote>/. Solo el más reciente de saldos (FpApertura.lotePendiente): ni uno
       anterior al que se llevó ni un lote de auxiliares. */
    function pintarLotePendiente() {
        const caja = vaciar($('[data-fp-lote-pendiente]'));
        const ultimo = A.lotePendiente(estado.detalle && estado.detalle.archivos);
        caja.hidden = !ultimo || !!estado.lote || !puede().mapear;
        if (caja.hidden) return;
        caja.appendChild(nodo('span', {text: 'Hay un archivo de saldos subido y sin llevar a la apertura: ' + ultimo.nombre + ' (' + fechaHora(ultimo.subido_en) + '). '}));
        caja.appendChild(nodo('button', {type: 'button', class: 'btn btn-outline-secondary btn-sm', text: 'Revisarlo', onclick: async function () {
            const r = await fp.leer(A.ruta('lote', ultimo.id));
            if (!r.ok) {
                fallo(r);
                return;
            }
            abrirLote(r.datos.lote);
        }}));
    }

    // ------------------------------------------- importar el balance

    formImportar.elements.archivo.addEventListener('change', function () { claveros.importar.renovar(); });
    formImportar.addEventListener('submit', function (evento) {
        evento.preventDefault();
        fp.ocupado(formImportar, async function () {
            fp.quitarErrores(formImportar);
            const archivo = formImportar.elements.archivo.files[0];
            const problema = A.revisarArchivo(archivo, limites.tabla, limites.peticion);
            if (problema) {
                fp.pintarErrores(formImportar, {archivo: [problema]});
                fp.avisar('No se subió el archivo: ' + problema, 'error');
                return;
            }
            const r = await fp.subir(A.ruta('importar', apertura().id), {archivo: archivo, tipo: 'saldos'}, {clavero: claveros.importar});
            if (r.ok) {
                abrirLote(r.datos.lote);
                fp.avisar('Archivo leído: revisa sus filas y llévalo a la apertura. Todavía no se escribió nada en la apertura.', 'info');
                return;
            }
            if (r.codigo === 'clave_usada') claveros.importar.renovar();
            const errores = A.erroresDelArchivo(r);
            if (errores.archivo || r.tipo === 'validacion') {
                const sueltos = fp.pintarErrores(formImportar, errores);
                fp.avisar(r.tipo === 'grande' ? r.texto : 'No se pudo usar el archivo: ' + [].concat(errores.archivo || []).join(' '), 'error',
                    {detalle: sueltos});
                return;
            }
            fallo(r, formImportar);
        });
    });

    function abrirLote(lote) {
        estado.lote = lote;
        estado.decisiones = {};
        (lote.decisiones || []).forEach(function (d) {
            estado.decisiones[d.fila] = {cuenta_id: d.cuenta_id, omitir: d.omitir, motivo: d.motivo, agrupar: d.agrupar,
                es_resultado_ejercicio: d.es_resultado_ejercicio};
        });
        estado.columnas = null;
        estado.erroresLote = {};
        estado.paginaLote = 1;
        estado.verFilas = (lote.filas || []).some(A.filaPorCorregir) ? 'corregir' : 'todas';
        estado.captura = null;
        cuentas().then(function () { pintarLote(); });
        pintarLote();
        pintarCaptura();
        const titulo = $('#apTituloLote');
        if (titulo) {
            titulo.setAttribute('tabindex', '-1');
            titulo.focus();
        }
    }

    function filasVisibles() {
        const conError = A.filasConError(estado.erroresLote);
        return (estado.lote.filas || []).filter(function (fila) {
            return estado.verFilas === 'todas' || A.filaPorCorregir(fila) || conError[fila.fila] || estado.decisiones[fila.fila];
        });
    }

    function opcionesDeColumna(select, elegida) {
        vaciar(select);
        select.appendChild(nodo('option', {value: '', text: '(ninguna)'}));
        (estado.lote.encabezados || []).forEach(function (e) { select.appendChild(nodo('option', {value: e, text: e})); });
        select.value = elegida || '';
    }

    function decisionDe(n) {
        estado.decisiones[n] = estado.decisiones[n] || {};
        return estado.decisiones[n];
    }

    function celda(etiqueta, hijos) {
        return nodo('td', {'data-label': etiqueta}, hijos);
    }

    function filaDelLote(fila, editable) {
        const n = fila.fila, d = estado.decisiones[n] || {};
        const tr = nodo('tr', {'data-fila': String(n), 'data-estado': fila.estado});
        tr.appendChild(celda('Fila', [nodo('span', {'data-campo': 'fila', text: String(n)})]));
        tr.appendChild(celda('Rubro de origen', [nodo('code', {'data-campo': 'codigo', text: fila.codigo || '—'}), ' ',
            nodo('span', {'data-campo': 'rubro', text: fila.rubro || ''})]));
        const cuentaActual = d.cuenta_id ? cuentaPorId(d.cuenta_id) : null;
        const enCuenta = [nodo('span', {'data-campo': 'cuenta', text: fila.cuenta ? A.etiquetaDeCuenta(fila.cuenta) : 'sin cuenta'})];
        if (editable && !d.omitir) {
            const valor = d.cuenta_texto !== undefined ? d.cuenta_texto : (cuentaActual ? A.etiquetaDeCuenta(cuentaActual) : '');
            enCuenta.push(nodo('label', {class: 'sr-only', for: 'apFilaCuenta' + n, text: 'Otra cuenta para la fila ' + n}));
            enCuenta.push(nodo('input', {type: 'text', class: 'form-control form-control-sm', id: 'apFilaCuenta' + n, name: 'cuenta_id',
                list: 'apCuentas', value: valor, placeholder: fila.cuenta ? 'otra cuenta (opcional)' : 'elige la cuenta', autocomplete: 'off'}));
        }
        tr.appendChild(celda('Cuenta de destino', enCuenta));
        tr.appendChild(celda('Debe', [nodo('span', {class: 'fp-work-money', 'data-campo': 'debe', text: importe(fila.debe)})]));
        tr.appendChild(celda('Haber', [nodo('span', {class: 'fp-work-money', 'data-campo': 'haber', text: importe(fila.haber)}),
            nodo('span', {'data-campo': 'saldo'})]));
        tr.appendChild(celda('Estado', [tag(fila.estado, A.ESTADOS_DE_FILA[fila.estado] || fila.estado)].concat(
            (fila.errores || []).length ? [nodo('ul', {class: 'ap-errores-fila'}, fila.errores.map(function (t) { return nodo('li', {text: t}); }))] : [])));
        const hacer = [];
        if (editable) {
            hacer.push(nodo('div', {class: 'form-check'}, [
                nodo('input', {type: 'checkbox', class: 'form-check-input', id: 'apOmitir' + n, name: 'omitir', checked: !!d.omitir}),
                nodo('label', {class: 'form-check-label', for: 'apOmitir' + n, text: 'Omitir (subtotal o fila que no va)'})]));
            if (d.omitir) {
                hacer.push(nodo('label', {class: 'sr-only', for: 'apMotivo' + n, text: 'Motivo para omitir la fila ' + n}));
                hacer.push(nodo('input', {type: 'text', class: 'form-control form-control-sm', id: 'apMotivo' + n, name: 'motivo', maxlength: '300',
                    value: d.motivo || '', placeholder: 'por qué se omite (obligatorio)'}));
            } else {
                if (fila.estado === 'duplicada' || d.agrupar) {
                    hacer.push(nodo('div', {class: 'form-check'}, [
                        nodo('input', {type: 'checkbox', class: 'form-check-input', id: 'apAgrupar' + n, name: 'agrupar', checked: !!d.agrupar}),
                        nodo('label', {class: 'form-check-label', for: 'apAgrupar' + n, text: 'Sumar con la otra fila de esa cuenta'})]));
                }
                const laCuenta = cuentaActual || (fila.cuenta ? cuentaPorId(fila.cuenta.id) : null);
                if ((laCuenta && laCuenta.clase === 'patrimonio') || d.es_resultado_ejercicio) {
                    hacer.push(nodo('div', {class: 'form-check'}, [
                        nodo('input', {type: 'checkbox', class: 'form-check-input', id: 'apResultadoFila' + n, name: 'es_resultado_ejercicio',
                            checked: !!d.es_resultado_ejercicio}),
                        nodo('label', {class: 'form-check-label', for: 'apResultadoFila' + n, text: 'Es el resultado del ejercicio'})]));
                }
            }
        }
        tr.appendChild(celda('Qué hacer', hacer.length ? hacer : [nodo('span', {class: 'ap-nota', text: fila.estado === 'valida' ? 'nada' : '—'})]));
        return tr;
    }

    function pintarLote() {
        const seccion = $('[data-fp-lote]');
        const lote = estado.lote;
        seccion.hidden = !lote;
        if (!lote) return;
        const editable = puede().mapear;
        $('[data-fp-lote-nombre]').textContent = lote.archivo + ' · ' + fp.formato.tamano(lote.tamano) + ' · huella ' + String(lote.sha256 || '').slice(0, 12);
        const r = lote.resumen || {};
        const resumen = vaciar($('[data-fp-lote-resumen]'));
        [['Listas', r.validas], ['Sin cuenta', r.sin_cuenta], ['De grupo', r.de_grupo], ['Repetidas', r.duplicadas],
            ['Con error', r.con_error], ['Omitidas', r.omitidas]].forEach(function (par) { resumen.appendChild(cifra(par[0], String(par[1] || 0))); });
        resumen.appendChild(cifra('Debe', importe(r.debe)));
        resumen.appendChild(cifra('Haber', importe(r.haber)));
        resumen.appendChild(cifra('Diferencia', importe(r.diferencia)));
        if ((r.faltan_columnas || []).length) {
            resumen.appendChild(nodo('div', {class: 'ap-ancho alert alert-warning mb-0'}, r.faltan_columnas.map(function (t) { return nodo('p', {class: 'mb-0', text: t}); })));
        }
        const elegidas = estado.columnas || lote.columnas || {};
        $$('select[data-columna]', formMapear).forEach(function (select) {
            opcionesDeColumna(select, elegidas[select.dataset.columna]);
            select.disabled = !editable;
        });
        $$('input[name="ver_filas"]', formMapear).forEach(function (radio) { radio.checked = radio.value === estado.verFilas; });
        const visibles = filasVisibles();
        const paginas = Math.max(1, Math.ceil(visibles.length / POR_PAGINA_LOTE));
        estado.paginaLote = Math.min(estado.paginaLote, paginas);
        // Las filas se rehacen: el control que tenía el foco se vuelve a enfocar por su id (con teclado, quien corrige la
        // fila 80 no vuelve al principio de la tabla; REV-U2-2).
        const activo = document.activeElement;
        const foco = activo && activo.id && formMapear.contains(activo) ? activo.id : '';
        const cuerpo = vaciar($('tbody[data-lista="filas"]', formMapear));
        visibles.slice((estado.paginaLote - 1) * POR_PAGINA_LOTE, estado.paginaLote * POR_PAGINA_LOTE).forEach(function (fila) {
            cuerpo.appendChild(filaDelLote(fila, editable));
        });
        if (!visibles.length) cuerpo.appendChild(nodo('tr', {}, [nodo('td', {colspan: '7', text: 'Ninguna fila tiene nada que corregir.'})]));
        const enfocar = foco ? document.getElementById(foco) : null;
        if (enfocar && enfocar !== document.activeElement) enfocar.focus();
        paginador($('[data-fp-paginas-lote]'), estado.paginaLote, paginas, visibles.length, function (p) {
            estado.paginaLote = p;
            pintarLote();
            repintarErroresDelLote(false);
        });
        $$('.fp-work-actions button', formMapear).forEach(function (b) { b.hidden = !editable && b.type === 'submit'; });
    }

    function paginador(caja, actual, paginas, total, ir) {
        vaciar(caja);
        if (paginas <= 1) return;
        caja.appendChild(nodo('span', {text: 'Página ' + actual + ' de ' + paginas + ' (' + total + ')'}));
        caja.appendChild(nodo('button', {type: 'button', class: 'btn btn-outline-secondary btn-sm', text: 'Anterior', disabled: actual <= 1,
            onclick: function () { ir(actual - 1); }}));
        caja.appendChild(nodo('button', {type: 'button', class: 'btn btn-outline-secondary btn-sm', text: 'Siguiente', disabled: actual >= paginas,
            onclick: function () { ir(actual + 1); }}));
    }

    function repintarErroresDelLote(conAviso) {
        if (!Object.keys(estado.erroresLote).length) return [];
        const sueltos = fp.pintarErrores(formMapear, estado.erroresLote);
        if (conAviso) fp.avisar('Revisa las filas marcadas: no se escribió nada en la apertura.', 'error', {detalle: sueltos});
        return sueltos;
    }

    formMapear.addEventListener('change', function (evento) {
        const campo = evento.target;
        if (campo.name === 'ver_filas') {
            estado.verFilas = campo.value;
            estado.paginaLote = 1;
            pintarLote();
            repintarErroresDelLote(false);
            return;
        }
        if (campo.dataset.columna) {
            estado.columnas = Object.assign({}, estado.columnas || estado.lote.columnas || {});
            estado.columnas[campo.dataset.columna] = campo.value || null;
            return;
        }
        const tr = campo.closest('tr[data-fila]');
        if (!tr) return;
        const d = decisionDe(Number(tr.dataset.fila));
        if (campo.name === 'omitir') {
            d.omitir = campo.checked;
            pintarLote();
            const motivo = $('tr[data-fila="' + tr.dataset.fila + '"] [name="motivo"]', formMapear);
            if (motivo) motivo.focus();
        } else if (campo.name === 'agrupar' || campo.name === 'es_resultado_ejercicio') {
            d[campo.name] = campo.checked;
        } else if (campo.name === 'cuenta_id') {
            d.cuenta_texto = campo.value;
            const id = A.resolverCuenta(campo.value, A.cuentasElegibles(estado.cuentas));
            d.cuenta_id = id || null;
            // Después de que el Tab mueva el foco: así se vuelve a enfocar el control siguiente, no este.
            repintarLoteDespues();
        }
    });

    let repintarLote = 0;
    function repintarLoteDespues() {
        clearTimeout(repintarLote);
        repintarLote = setTimeout(function () {
            repintarLote = 0;
            pintarLote();
        }, 0);
    }

    /* Lo que quedó por repintar se pinta ya (antes de enviar: un repintado posterior borraría las marcas de error). */
    function repintarLoteYa() {
        if (!repintarLote) return;
        clearTimeout(repintarLote);
        repintarLote = 0;
        pintarLote();
    }

    formMapear.addEventListener('input', function (evento) {
        const campo = evento.target, tr = campo.closest('tr[data-fila]');
        if (!tr) return;
        if (campo.name === 'motivo') decisionDe(Number(tr.dataset.fila)).motivo = campo.value;
        if (campo.name === 'cuenta_id') decisionDe(Number(tr.dataset.fila)).cuenta_texto = campo.value;
    });
    $('[data-fp-cerrar-lote]').addEventListener('click', function () {
        estado.lote = null;
        estado.decisiones = {};
        estado.erroresLote = {};
        pintarLote();
    });

    formMapear.addEventListener('submit', function (evento) {
        evento.preventDefault();
        fp.ocupado(formMapear, async function () {
            repintarLoteYa();
            fp.quitarErrores(formMapear);
            let revision = A.cuentasDeLasDecisiones(estado.decisiones, A.cuentasElegibles(await cuentas()));
            if (revision.desconocidas) revision = A.cuentasDeLasDecisiones(estado.decisiones, A.cuentasElegibles(await cuentas(true)));
            Object.keys(revision.ids).forEach(function (fila) { estado.decisiones[fila].cuenta_id = revision.ids[fila]; });
            const locales = revision.errores;
            if (Object.keys(locales).length) {
                estado.erroresLote = locales;
                estado.verFilas = 'corregir';
                pintarLote();
                repintarErroresDelLote(true);
                return;
            }
            const armado = A.decisionesDelLote(estado.decisiones);
            const cuerpo = {version: apertura().version, lote_id: estado.lote.id, decisiones: armado.decisiones};
            const columnas = estado.columnas ? A.columnasCambiadas(estado.lote, estado.columnas) : null;
            if (columnas) cuerpo.columnas = columnas;
            const r = await fp.enviar(A.ruta('mapear', apertura().id), cuerpo);
            if (r.ok) {
                const a = r.datos.apertura;
                estado.lote = null;
                estado.decisiones = {};
                estado.erroresLote = {};
                fp.avisar('Archivo llevado a la apertura: ' + A.plural(A.vigentes(r.datos.lineas).length, 'línea', 'líneas') + '; debe '
                    + importe(a.debe) + ', haber ' + importe(a.haber) + ', diferencia ' + importe(a.diferencia) + '.', 'exito');
                await cargar('saldos');
                return;
            }
            if (r.tipo === 'validacion' || (r.tipo === 'no_existe' && Object.keys(r.errores || {}).length)) {
                estado.erroresLote = A.erroresDelLote(r.errores, armado.posiciones);
                estado.verFilas = 'corregir';
                estado.paginaLote = 1;
                pintarLote();
                const sueltos = repintarErroresDelLote(false);
                fp.avisar((r.texto || 'Revisa los datos marcados.') + ' No se escribió nada en la apertura: corrige las filas marcadas o la fuente.', 'error',
                    {detalle: sueltos});
                return;
            }
            fallo(r, formMapear);
        });
    });

    // ------------------------------------------- captura directa

    function abrirCaptura() {
        estado.lote = null;
        estado.captura = A.vigentes(estado.lineas).map(function (l) {
            return {cuenta_texto: l.cuenta ? l.cuenta.codigo + ' · ' + l.cuenta.nombre : '', rubro: l.rubro || '', debe: l.debe || '',
                haber: l.haber || '', es_resultado_ejercicio: !!l.es_resultado_ejercicio};
        });
        if (!estado.captura.length) estado.captura = [{}, {}];
        cuentas();
        pintarLote();
        pintarCaptura();
        const primero = $('[data-fp-captura] input[name="cuenta_id"]');
        if (primero) primero.focus();
    }

    $('[data-fp-abrir-captura]').addEventListener('click', abrirCaptura);
    $('[data-fp-cerrar-captura]').addEventListener('click', function () {
        estado.captura = null;
        pintarCaptura();
    });

    function leerCaptura() {
        if (!estado.captura) return;
        estado.captura = $$('tbody[data-lista="lineas"] tr[data-fila]', formCapturar).map(function (tr) {
            return {cuenta_texto: $('[name="cuenta_id"]', tr).value, rubro: $('[name="rubro"]', tr).value, debe: $('[name="debe"]', tr).value,
                haber: $('[name="haber"]', tr).value, es_resultado_ejercicio: $('[name="es_resultado_ejercicio"]', tr).checked};
        });
    }

    function entrada(nombre, etiqueta, i, valor, extra) {
        const id = 'apCaptura' + nombre + i;
        return [nodo('label', {class: 'sr-only', for: id, text: etiqueta + ' de la línea ' + (i + 1)}),
            nodo('input', Object.assign({type: 'text', class: 'form-control form-control-sm', id: id, name: nombre, value: valor || ''}, extra || {}))];
    }

    function pintarCaptura() {
        const seccion = $('[data-fp-captura]');
        seccion.hidden = !estado.captura || !puede().mapear;
        if (seccion.hidden) return;
        const cuerpo = vaciar($('tbody[data-lista="lineas"]', formCapturar));
        estado.captura.forEach(function (fila, i) {
            const tr = nodo('tr', {'data-fila': String(i)});
            tr.appendChild(celda('Cuenta', entrada('cuenta_id', 'Cuenta', i, fila.cuenta_texto, {list: 'apCuentas', autocomplete: 'off',
                placeholder: 'código · nombre'})));
            tr.appendChild(celda('Rubro', entrada('rubro', 'Rubro', i, fila.rubro, {maxlength: '200'})));
            tr.appendChild(celda('Debe', entrada('debe', 'Debe', i, fila.debe, {inputmode: 'decimal', placeholder: 'vacío = pendiente'})));
            tr.appendChild(celda('Haber', entrada('haber', 'Haber', i, fila.haber, {inputmode: 'decimal', placeholder: 'vacío = pendiente'})));
            tr.appendChild(celda('Resultado del ejercicio', [nodo('div', {class: 'form-check'}, [
                nodo('input', {type: 'checkbox', class: 'form-check-input', id: 'apCapturaRes' + i, name: 'es_resultado_ejercicio',
                    checked: !!fila.es_resultado_ejercicio}),
                nodo('label', {class: 'form-check-label', for: 'apCapturaRes' + i, text: 'Sí'})])]));
            tr.appendChild(celda('Quitar', [nodo('button', {type: 'button', class: 'btn btn-outline-secondary btn-sm', 'data-quitar': String(i),
                text: 'Quitar', 'aria-label': 'Quitar la línea ' + (i + 1)})]));
            cuerpo.appendChild(tr);
        });
    }

    $('[data-fp-agregar-linea]').addEventListener('click', function () {
        leerCaptura();
        estado.captura.push({});
        pintarCaptura();
        const filas = $$('tbody[data-lista="lineas"] tr[data-fila]', formCapturar);
        $('[name="cuenta_id"]', filas[filas.length - 1]).focus();
    });
    formCapturar.addEventListener('click', function (evento) {
        const boton = evento.target.closest('[data-quitar]');
        if (!boton) return;
        leerCaptura();
        estado.captura.splice(Number(boton.dataset.quitar), 1);
        pintarCaptura();
    });

    formCapturar.addEventListener('submit', function (evento) {
        evento.preventDefault();
        fp.ocupado(formCapturar, async function () {
            fp.quitarErrores(formCapturar);
            leerCaptura();
            // Las filas vacías y las cuentas que no son de la lista se marcan en su fila sin enviar nada (REV-U2-5 y 6).
            let revision = A.revisarCaptura(estado.captura, A.cuentasElegibles(await cuentas()));
            if (revision.desconocidas) revision = A.revisarCaptura(estado.captura, A.cuentasElegibles(await cuentas(true)));
            if (Object.keys(revision.errores).length) {
                const sueltos = fp.pintarErrores(formCapturar, revision.errores);
                fp.avisar('Revisa las filas marcadas: no se guardó nada.', 'error', {detalle: sueltos});
                return;
            }
            const r = await fp.enviar(A.ruta('mapear', apertura().id), {version: apertura().version, lineas: A.lineasDeCaptura(revision.filas)});
            if (r.ok) {
                estado.captura = null;
                const a = r.datos.apertura;
                fp.avisar('Saldos guardados: debe ' + importe(a.debe) + ', haber ' + importe(a.haber) + ', diferencia ' + importe(a.diferencia)
                    + (r.datos.retiradas ? '; ' + A.plural(r.datos.retiradas, 'línea retirada', 'líneas retiradas') : '') + '.', 'exito');
                await cargar('saldos');
                return;
            }
            fallo(r, formCapturar);
        });
    });

    // ------------------------------------------- las líneas

    function pintarLineas() {
        const seccion = $('[data-fp-lineas]');
        const todas = estado.lineas, lineas = A.vigentes(todas);
        seccion.hidden = !lineas.length && !estado.lineas.length;
        if (seccion.hidden) return;
        const retiradas = todas.length - lineas.length;
        $('[data-fp-lineas-cuenta]').textContent = A.plural(lineas.length, 'línea', 'líneas') + (retiradas ? ' · ' + A.plural(retiradas, 'retirada', 'retiradas') : '');
        const paginas = Math.max(1, Math.ceil(lineas.length / POR_PAGINA_LINEAS));
        estado.paginaLineas = Math.min(estado.paginaLineas, paginas);
        const cuerpo = vaciar($('[data-fp-lineas-cuerpo]'));
        lineas.slice((estado.paginaLineas - 1) * POR_PAGINA_LINEAS, estado.paginaLineas * POR_PAGINA_LINEAS).forEach(function (l) {
            const cuenta = l.cuenta;
            const enCuenta = cuenta ? [nodo('span', {text: A.etiquetaDeCuenta(cuenta)})] : [nodo('span', {text: 'sin cuenta'})];
            if (cuenta && !cuenta.clase) {
                enCuenta.push(nodo('small', {}, [nodo('a', {href: fp.paginaUrl('cuentas', {}, {cuenta: cuenta.id}), text: 'Sin clase: asígnala en el plan'})]));
            }
            const detalle = l.auxiliares || {};
            const tr = nodo('tr', {'data-linea': String(l.id), class: estado.resaltadas.indexOf(l.id) !== -1 ? 'ap-resaltada' : null}, [
                celda('Rubro de origen', [l.codigo_origen ? nodo('code', {text: l.codigo_origen}) : null, ' ', l.rubro || '',
                    l.es_resultado_ejercicio ? nodo('small', {text: 'Resultado del ejercicio'}) : null]),
                celda('Cuenta', enCuenta),
                celda('Debe', [nodo('span', {class: 'fp-work-money', text: importe(l.debe)})]),
                celda('Haber', [nodo('span', {class: 'fp-work-money', text: importe(l.haber)})]),
                celda('Detalle necesario', [l.detalle ? nodo('span', {text: A.DETALLES[l.detalle] || l.detalle}) : null, ' ',
                    tag(detalle.estado === 'conciliada' ? 'conciliada' : (detalle.estado === 'sin_declarar' ? 'no_aplica' : 'pendiente'),
                        A.ESTADOS_DE_DETALLE[detalle.estado] || detalle.estado || '—'),
                    detalle.estado && detalle.estado !== 'sin_declarar' ? nodo('small', {text: 'Explicado: ' + importe(detalle.detallado) + ' en '
                        + A.plural(detalle.filas || 0, 'fila', 'filas')}) : null,
                    X && X.textoDetalleDifiere(l, A.DETALLES) ? nodo('small', {class: 'ap-difiere', 'data-fp-difiere': '', text: X.textoDetalleDifiere(l, A.DETALLES)}) : null])
            ]);
            cuerpo.appendChild(tr);
        });
        paginador($('[data-fp-paginas-lineas]'), estado.paginaLineas, paginas, lineas.length, function (p) {
            estado.paginaLineas = p;
            pintarLineas();
        });
        const acciones = vaciar($('[data-fp-lineas-acciones]'));
        if (puede().mapear && lineas.length <= 300) {
            acciones.appendChild(nodo('button', {type: 'button', class: 'btn btn-outline-secondary', text: 'Corregir los saldos a mano', onclick: abrirCaptura}));
        }
        if (apertura().estado === 'borrador' || apertura().estado === 'en_revision') {
            acciones.appendChild(nodo('button', {type: 'button', class: 'btn btn-primary', 'data-ir': 'auxiliares', text: 'Continuar con el detalle de los saldos'}));
        }
    }

    // ------------------------------------------- el encabezado

    function pintarAmbitos(actual, editable) {
        const caja = vaciar($('[data-fp-ambitos]'));
        const declarados = {};
        (actual.ambitos_no_aplican || []).forEach(function (a) { declarados[a.ambito] = a; });
        A.AMBITOS.forEach(function (par) {
            const ambito = par[0], declarado = declarados[ambito];
            const fila = nodo('div', {class: 'ap-ambito', 'data-ambito': ambito}, [
                nodo('div', {class: 'form-check'}, [
                    nodo('input', {type: 'checkbox', class: 'form-check-input', id: 'apAmbito' + ambito, name: 'ambito', value: ambito,
                        checked: !!declarado, disabled: !editable}),
                    nodo('label', {class: 'form-check-label', for: 'apAmbito' + ambito, text: par[1] + ': no aplica'})]),
                nodo('div', {class: 'form-group', hidden: !declarado}, [
                    nodo('label', {class: 'sr-only', for: 'apNota' + ambito, text: 'Por qué no aplica ' + par[1]}),
                    nodo('input', {type: 'text', class: 'form-control form-control-sm', id: 'apNota' + ambito, name: 'nota', maxlength: '300',
                        value: declarado ? declarado.nota || '' : '', placeholder: 'por qué no aplica', disabled: !editable})]),
                declarado && declarado.declarado_por ? nodo('small', {text: 'Declarado por ' + declarado.declarado_por + ' el '
                    + fechaHora(declarado.declarado_en)}) : null
            ]);
            caja.appendChild(fila);
        });
    }

    function pintarEncabezado() {
        const seccion = $('[data-fp-bloque="encabezado"]');
        const actual = apertura(), config = configuracion() || {};
        seccion.hidden = !actual;
        if (!actual) return;
        const editable = puede().editar;
        const modalidad = config.modalidad || 'saldos';
        $$('[data-solo]', formEncabezado).forEach(function (n) { n.hidden = n.dataset.solo !== modalidad; });
        const campos = formEncabezado.elements;
        campos.fecha_corte.value = actual.fecha_corte || '';
        campos.historial_hasta.value = config.historial_hasta || '';
        campos.fuente.value = actual.fuente || '';
        campos.fuente_detalle.value = actual.fuente_detalle || '';
        campos.resultado_ejercicio.value = actual.resultado_ejercicio || '';
        campos.resultado_acumulado.value = actual.resultado_acumulado || '';
        campos.inventario_modo.value = actual.inventario_modo || 'solo_conciliar';
        ['fecha_corte', 'historial_hasta', 'fuente', 'fuente_detalle', 'resultado_ejercicio', 'resultado_acumulado', 'inventario_modo'].forEach(function (c) {
            campos[c].disabled = !editable;
        });
        pintarAmbitos(actual, editable);
        $('button[type="submit"]', formEncabezado).hidden = !editable;
    }

    formEncabezado.addEventListener('change', function (evento) {
        if (evento.target.name !== 'ambito') return;
        const fila = evento.target.closest('[data-ambito]');
        const grupo = $('.form-group', fila);
        grupo.hidden = !evento.target.checked;
        if (evento.target.checked) $('[name="nota"]', fila).focus();
    });

    formEncabezado.addEventListener('submit', function (evento) {
        evento.preventDefault();
        fp.ocupado(formEncabezado, async function () {
            fp.quitarErrores(formEncabezado);
            const campos = formEncabezado.elements, config = configuracion() || {};
            const valores = {fuente: campos.fuente.value, fuente_detalle: campos.fuente_detalle.value,
                resultado_ejercicio: campos.resultado_ejercicio.value, resultado_acumulado: campos.resultado_acumulado.value,
                inventario_modo: campos.inventario_modo.value, ambitos: []};
            if (config.modalidad === 'historial') valores.historial_hasta = campos.historial_hasta.value;
            else valores.fecha_corte = campos.fecha_corte.value;
            $$('[data-ambito]', formEncabezado).forEach(function (fila) {
                fila.removeAttribute('data-fila');
                const marcado = $('[name="ambito"]', fila);
                if (!marcado.checked) return;
                fila.setAttribute('data-fila', String(valores.ambitos.length));   // la posición enviada: los errores la traen
                valores.ambitos.push({ambito: marcado.value, nota: $('[name="nota"]', fila).value});
            });
            const cambios = A.cambiosDelEncabezado(apertura(), config, valores);
            if (!Object.keys(cambios).length) {
                fp.avisar('No hay cambios que guardar.', 'info');
                return;
            }
            const r = await fp.enviar(A.ruta('detalle', apertura().id), Object.assign({version: apertura().version}, cambios), {metodo: 'PATCH'});
            if (r.ok) {
                fp.avisar('Encabezado guardado.', 'exito');
                await cargar('saldos');
                return;
            }
            fallo(r, formEncabezado);
        });
    });

    // ---------------------------------------------------------------- 3 · detalle de los saldos

    const COBERTURAS = [['clientes', 'Clientes'], ['proveedores', 'Proveedores'], ['inventario', 'Inventario'], ['bancos', 'Bancos'],
        ['activos', 'Activos fijos'], ['tributario', 'Saldos tributarios']];

    function coberturaDe(cobertura, ambito) {
        if (!cobertura) return null;
        if (ambito === 'clientes' || ambito === 'proveedores') {
            const cartera = cobertura.cartera || {};
            const propio = cartera[ambito] || {};
            return {estado: propio.estado, cuenta: propio.cuenta, detallado: propio.detallado,
                causas: (cartera.causas_detalle || []).filter(function (c) { return c.texto.indexOf(ambito === 'clientes' ? 'clientes' : 'proveedores') !== -1; })
                    .map(function (c) { return c.texto; })};
        }
        const c = cobertura[ambito] || {};
        return {estado: c.estado, cuenta: c.cuenta, detallado: c.detallado, causas: c.causas || [], bloque: c};
    }

    /* Las cuentas de control de un ámbito (P3: `cuentas[]` con lo que falta o sobra en cada una) y su total; en la cartera,
       las del ámbito (clientes o proveedores). */
    function cuentasDelAmbito(cobertura, ambito) {
        if (!X || !cobertura) return null;
        const de = ambito === 'clientes' || ambito === 'proveedores' ? cobertura.cartera : cobertura[ambito];
        if (!de || !Array.isArray(de.cuentas)) return null;
        const propias = ambito === 'clientes' || ambito === 'proveedores'
            ? {cuentas: de.cuentas.filter(function (c) { return c.ambito === ambito; })} : de;
        const filas = X.cuentasDeControl(propias, importe);
        const total = ambito === 'clientes' || ambito === 'proveedores' ? '' : X.textoFaltaSobra(de, importe);
        if (!filas.length && !total) return null;
        return nodo('div', {class: 'ap-cuentas-control', 'data-fp-cuentas': ambito}, [total ? nodo('small', {text: total}) : null,
            filas.length ? nodo('ul', {class: 'ap-lista-corta'}, filas.map(function (f) {
                return nodo('li', {'data-linea': String(f.linea_id), 'data-efecto': f.efecto || ''}, [nodo('small', {text: f.codigo + ' · ' + f.nombre
                    + ': ' + f.texto})]);
            })) : null]);
    }

    function tablaDeCobertura(cobertura) {
        const contabilidad = (cobertura || {}).contabilidad || {};
        const lista = nodo('ul', {class: 'ap-estados'});
        lista.appendChild(nodo('li', {}, [nodo('span', {text: 'Contabilidad'}),
            tag(contabilidad.estado, A.ESTADOS_DE_COBERTURA[contabilidad.estado] || contabilidad.estado || '—'),
            (contabilidad.causas || []).length ? nodo('small', {text: contabilidad.causas.join(' ')}) : null]));
        COBERTURAS.forEach(function (par) {
            const c = coberturaDe(cobertura, par[0]);
            if (!c) return;
            lista.appendChild(nodo('li', {'data-cobertura': par[0]}, [nodo('span', {text: par[1]}),
                tag(c.estado, A.ESTADOS_DE_COBERTURA[c.estado] || c.estado || '—'),
                c.cuenta !== null && c.cuenta !== undefined ? nodo('small', {text: 'En la apertura ' + importe(c.cuenta) + '; explicado '
                    + importe(c.detallado)}) : null,
                c.causas.length ? nodo('small', {text: c.causas.join(' ')}) : null,
                cuentasDelAmbito(cobertura, par[0])]));
        });
        return lista;
    }

    function pintarAuxiliares() {
        const caja = vaciar($('[data-fp-cobertura]'));
        if (!apertura()) return;
        caja.appendChild(nodo('div', {class: 'ap-tarjeta'}, [nodo('h3', {text: 'Cómo está el detalle de cada saldo'}),
            tablaDeCobertura(estado.datos.cobertura),
            nodo('p', {class: 'ap-nota', text: 'Un detalle faltante se muestra como pendiente, no como cero. Las cuentas cuyo detalle no se complete antes de confirmar se aceptan una por una como incompletas y quedan visibles como pendientes.'})]));
    }

    // ---------------------------------------------------------------- 4 · revisar y confirmar

    const formRespaldo = $('[data-fp-respaldo]');
    const formEnviar = $('[data-fp-enviar]');
    const formConfirmar = $('[data-fp-confirmar]');
    const formDevolver = $('[data-fp-devolver]');
    const formDescartar = $('[data-fp-descartar]');

    async function validar() {
        const actual = apertura();
        if (!actual || !puede().validar) return;
        const caja = $('[data-fp-validacion]');
        vaciar(caja).appendChild(nodo('p', {class: 'fp-work-empty', text: 'Validando la apertura…'}));
        const r = await fp.enviar(A.ruta('validar', actual.id), {version: actual.version});
        if (!r.ok) {
            vaciar(caja);
            fallo(r);
            contar('fpValidaciones');
            return;
        }
        estado.validacion = Object.assign({}, r.datos, {deVersion: actual.version});
        pintarValidacion();
        pintarConfirmar();
        contar('fpValidaciones');
    }

    /* Vincular desde el bloqueo `auxiliar_duplica_operativo` (P1): el documento de la apertura y la cuenta de la aplicación
       con su mismo tercero y número. */
    async function vincularDesdeElBloqueo(documento, boton) {
        const campo = documento.cxc_id !== undefined ? 'cxc_id' : 'cxp_id';
        const cuerpo = {version: apertura().version};
        cuerpo[campo] = documento[campo];
        boton.disabled = true;
        const r = await fp.enviar(X.ruta('vincular', documento.auxiliar_id), cuerpo);
        boton.disabled = false;
        if (r.ok) {
            fp.avisar('Documento vinculado con la cuenta ' + documento.numero + ' de la aplicación: se cobra o paga por el flujo de siempre.', 'exito',
                {detalle: (r.datos.avisos || []).map(function (a) { return a.texto; })});
            estado.validacion = null;
            await cargar('revisar');
            return;
        }
        fallo(r);
    }

    function enlace(url, texto) {
        return nodo('a', {href: url, text: texto});
    }

    /* El detalle de un bloqueo o una advertencia que traen los paquetes del servidor (lista única, entrada 5.4): los
       productos del inventario (P2), las cuentas de control (P3), los documentos que ya están en la aplicación y los
       vínculos (P1). Nada si no hay auxiliares_comun.js o el aviso no trae detalle. */
    function detalleDelAviso(aviso, conocidos) {
        if (!X) return null;
        const partes = [];
        if (Array.isArray(aviso.productos) && aviso.productos.length) {
            const anulables = aviso.codigo === 'saldo_inicial_posterior' ? X.movimientosAnulables(aviso) : null;
            const accion = X.accionDelInventario(aviso.codigo);
            partes.push(nodo('ul', {class: 'ap-lista-corta', 'data-fp-productos': aviso.codigo}, X.filasDeProductos(aviso, conocidos).map(function (p) {
                const nombre = p.texto || (p.codigo ? p.codigo + ' · ' + (p.nombre || '') : 'Producto N.º ' + p.id);
                const hijos = [nodo('span', {text: nombre + ' '})];
                if (p.kardex) hijos.push(enlace(p.kardex, anulables && anulables.length ? 'Anular en el kardex' : 'Ver el kardex'));
                p.compras.forEach(function (c) { hijos.push(' · ', enlace(c.url, 'Compra ' + c.numero)); });
                if (accion) hijos.push(' · ', enlace(accion.url, accion.texto));
                return nodo('li', {'data-producto': String(p.id)}, hijos);
            })));
            if (anulables) {
                const otros = aviso.de_otra_apertura || [];
                if (anulables.length) partes.push(nodo('small', {text: 'Anula en el kardex ' + A.plural(anulables.length, 'el movimiento', 'los movimientos')
                    + ' N.º ' + anulables.join(', ') + ' (saldo inicial registrado a mano).'}));
                if (otros.length) partes.push(nodo('small', {text: A.plural(otros.length, 'movimiento', 'movimientos') + ' (N.º ' + otros.join(', ')
                    + ') son de otra apertura: no se anulan desde el kardex, sino reversando o sustituyendo la apertura que los registró.'}));
            }
        }
        if (Array.isArray(aviso.cuentas) && aviso.cuentas.length) {
            partes.push(nodo('ul', {class: 'ap-lista-corta', 'data-fp-cuentas': aviso.codigo}, X.cuentasDeControl(aviso, importe).map(function (f) {
                return nodo('li', {'data-linea': String(f.linea_id)}, [nodo('span', {text: f.codigo + (f.nombre ? ' · ' + f.nombre : '') + ': ' + f.texto})]);
            })));
        }
        if (aviso.codigo === 'auxiliar_duplica_operativo' && Array.isArray(aviso.documentos)) {
            const puedeVincular = puede().editar;
            partes.push(nodo('ul', {class: 'ap-lista-corta', 'data-fp-documentos': ''}, aviso.documentos.map(function (d) {
                const cuenta = (d.cxc_id !== undefined ? 'la cuenta por cobrar ' : 'la cuenta por pagar ') + d.numero;
                const item = nodo('li', {'data-auxiliar': String(d.auxiliar_id)}, [nodo('span', {text: 'Auxiliar ' + d.auxiliar_id + ': ya está en la aplicación como ' + cuenta + '. '})]);
                if (puedeVincular) {
                    const boton = nodo('button', {type: 'button', class: 'btn btn-outline-secondary btn-sm', text: 'Vincular con ' + cuenta});
                    boton.addEventListener('click', function () { vincularDesdeElBloqueo(d, boton); });
                    item.appendChild(boton);
                }
                return item;
            })));
            partes.push(nodo('small', {text: 'Si de verdad es otro documento, anúlalo en el detalle de los saldos y escríbelo otra vez marcando «es otro documento», con su nota.'}));
        }
        if (aviso.codigo === 'vinculo_no_concilia' && Array.isArray(aviso.auxiliares)) {
            partes.push(nodo('ul', {class: 'ap-lista-corta'}, aviso.auxiliares.map(function (a) {
                return nodo('li', {text: 'Auxiliar ' + a.auxiliar_id + ': saldo inicial ' + importe(a.saldo_inicial) + '; la cuenta de la aplicación al corte, '
                    + importe(a.saldo_operativo_al_corte) + '.'});
            })));
        }
        if (aviso.codigo === 'vinculo_roto' && Array.isArray(aviso.auxiliares) && aviso.auxiliares.length) {
            partes.push(nodo('button', {type: 'button', class: 'btn btn-outline-secondary btn-sm', 'data-ir': 'auxiliares',
                text: 'Desvincularlos en el detalle de los saldos'}));
        }
        return partes.length ? nodo('div', {class: 'ap-detalle-aviso'}, partes) : null;
    }

    function pintarValidacion() {
        const caja = vaciar($('[data-fp-validacion]'));
        const v = estado.validacion, actual = apertura();
        estado.resaltadas = [];
        if (!actual) return;
        if (!v) {
            if (!puede().validar) {
                caja.appendChild(nodo('div', {class: 'ap-tarjeta'}, [nodo('h3', {text: 'Cómo está la apertura'}), tablaDeCobertura(estado.datos.cobertura),
                    nodo('p', {class: 'ap-nota', text: actual.estado === 'en_revision' || actual.estado === 'borrador'
                        ? 'Validar es de quien prepara la apertura.' : 'La apertura ya no está en preparación.'})]));
            }
            return;
        }
        const bloqueos = v.bloqueos || [], advertencias = v.advertencias || [];
        const conocidos = X ? X.productosConocidos(advertencias.concat(bloqueos)) : {};
        const cuadra = actual.diferencia === '0.00';
        const cuadre = nodo('ul', {class: 'ap-estados'}, [
            nodo('li', {}, [nodo('span', {text: 'Cuadre'}), nodo('b', {text: actual.diferencia === null || actual.diferencia === undefined
                ? 'pendiente: hay importes sin dato' : importe(actual.debe) + (cuadra ? ' = ' : ' ≠ ') + importe(actual.haber)}),
                actual.diferencia && actual.diferencia !== '0.00' ? nodo('small', {text: 'Diferencia ' + importe(actual.diferencia) + ': se corrige la fuente; no se inventa una cuenta para cuadrar.'}) : null]),
            nodo('li', {}, [nodo('span', {text: 'Revisión'}), tag(actual.estado, A.ESTADOS[actual.estado] || actual.estado)]),
            nodo('li', {}, [nodo('span', {text: 'Respaldo'}), A.respaldosVigentes(estado.detalle && estado.detalle.archivos).length
                ? tag('vigente', A.plural(A.respaldosVigentes(estado.detalle.archivos).length, 'respaldo vigente', 'respaldos vigentes'))
                : tag(actual.sin_saldos ? 'no_aplica' : 'pendiente', actual.sin_saldos ? 'No hace falta (sin saldos)' : 'Sin respaldo')])
        ]);
        caja.appendChild(nodo('div', {class: 'ap-rejilla'}, [
            nodo('section', {class: 'ap-tarjeta'}, [nodo('h3', {text: 'Una apertura, varios niveles de detalle'}), cuadre, tablaDeCobertura(v.cobertura)]),
            nodo('section', {class: 'ap-tarjeta', 'data-fp-resultado-validar': v.valida ? 'valida' : 'bloqueada'}, [
                nodo('h3', {text: v.valida ? 'Se puede enviar y confirmar' : 'Hay que corregir antes de enviar'}),
                bloqueos.length ? nodo('ul', {class: 'ap-bloqueos', 'data-fp-bloqueos': ''}, bloqueos.map(function (b) {
                    (b.lineas || []).forEach(function (id) { estado.resaltadas.push(id); });
                    const arreglo = A.arreglo(b, estado.lineas);
                    return nodo('li', {'data-codigo': b.codigo}, [nodo('span', {text: b.texto}),
                        arreglo ? nodo('a', {href: fp.paginaUrl(arreglo.pagina, {}, arreglo.consulta), text: arreglo.texto}) : null,
                        (b.lineas || []).length ? nodo('button', {type: 'button', class: 'btn btn-outline-secondary btn-sm', 'data-ir': 'saldos',
                            text: 'Ver ' + A.plural(b.lineas.length, 'línea', 'líneas')}) : null, detalleDelAviso(b, conocidos)]);
                })) : nodo('p', {text: 'Sin bloqueos.'}),
                advertencias.length ? nodo('details', {open: !bloqueos.length || null}, [nodo('summary', {text: A.plural(advertencias.length, 'advertencia', 'advertencias')}),
                    nodo('ul', {class: 'ap-advertencias', 'data-fp-advertencias': ''}, advertencias.map(function (a) {
                        return nodo('li', {'data-codigo': a.codigo, class: a.codigo === 'sin_respaldo' ? 'ap-importante' : null},
                            [nodo('span', {text: a.texto}), detalleDelAviso(a, conocidos)]);
                    }))]) : null,
                puede().validar ? nodo('button', {type: 'button', class: 'btn btn-outline-secondary', text: 'Volver a validar', onclick: validar}) : null
            ])
        ]));
        if ((v.reportes || []).length) {
            caja.appendChild(nodo('section', {class: 'ap-tarjeta'}, [nodo('h3', {text: 'Lo que podrás reportar'}),
                nodo('div', {class: 'table-responsive'}, [nodo('table', {class: 'table fp-work-cards ap-tabla'}, [
                    nodo('thead', {}, [nodo('tr', {}, ['Reporte', 'Información necesaria', 'Rango', 'Si falta'].map(function (t) { return nodo('th', {scope: 'col', text: t}); }))]),
                    nodo('tbody', {}, v.reportes.map(function (r) {
                        return nodo('tr', {}, [celda('Reporte', [A.NOMBRES_DE_REPORTE[r.reporte] || r.reporte]), celda('Información necesaria', [r.necesita]),
                            celda('Rango', [(r.desde ? fecha(r.desde) + ' a ' : 'hasta ') + fecha(r.hasta, '—')]),
                            celda('Si falta', [r.provisional ? tag('pendiente', 'Provisional') : tag('conciliada', 'Completo'),
                                (r.causas || []).length ? nodo('small', {text: r.causas.join(' ')}) : null])]);
                    }))])])]));
        }
        pintarLineas();
    }

    function pintarRespaldos() {
        const lista = vaciar($('[data-fp-respaldos]'));
        const archivos = (estado.detalle && estado.detalle.archivos) || [];
        const respaldos = archivos.filter(function (a) { return a.clase === 'respaldo'; });
        const lotes = A.lotesDeSaldos(archivos);   // los de auxiliares detallan los saldos: los lista U4
        const acciones = puede();
        if (!respaldos.length) lista.appendChild(nodo('li', {class: 'ap-nota', text: 'Todavía no hay ningún respaldo.'}));
        respaldos.forEach(function (r) {
            const item = nodo('li', {'data-respaldo': String(r.id)}, [
                nodo('div', {class: 'ap-encabezado'}, [nodo('b', {text: r.nombre}), tag(r.estado, r.estado === 'vigente' ? 'Vigente' : 'Anulado')]),
                nodo('small', {text: (r.descripcion ? r.descripcion + ' · ' : '') + fp.formato.tamano(r.tamano) + ' · subido por '
                    + (r.subido_por || '—') + ' el ' + fechaHora(r.subido_en)}),
                nodo('small', {class: 'ap-huella', title: r.sha256, text: 'Huella SHA-256: ' + r.sha256}),
                r.estado !== 'vigente' ? nodo('small', {text: 'Anulado por ' + (r.anulado_por || '—') + ' el ' + fechaHora(r.anulado_en) + ': ' + r.motivo_anulacion}) : null,
                nodo('div', {class: 'fp-work-actions'}, [
                    r.recurso ? nodo('a', {class: 'btn btn-outline-secondary btn-sm', href: fp.url(r.recurso.api), 'data-fp-download': '', text: 'Descargar'}) : null,
                    acciones.respaldar && r.estado === 'vigente' ? nodo('button', {type: 'button', class: 'btn btn-outline-secondary btn-sm',
                        'data-anular': String(r.id), text: 'Anular'}) : null])
            ]);
            lista.appendChild(item);
        });
        if (lotes.length) {
            lista.appendChild(nodo('li', {class: 'ap-lotes'}, [nodo('small', {text: 'Archivos de saldos importados (son el dato, no su respaldo): '
                + lotes.map(function (l) { return l.nombre + ' (' + (l.estado === 'aplicado' ? 'llevado a la apertura' : 'en vista previa') + ')'; }).join(', ')})]));
        }
        formRespaldo.hidden = !acciones.respaldar;
        $('[data-fp-limite="respaldo"]').textContent = (limites.respaldo || {}).texto || '';
    }

    $('[data-fp-respaldos]').addEventListener('click', function (evento) {
        const boton = evento.target.closest('[data-anular]');
        if (!boton) return;
        const item = boton.closest('li');
        if ($('form', item)) return;
        const id = boton.dataset.anular;
        const form = nodo('form', {class: 'ap-anular', novalidate: true}, [
            nodo('label', {for: 'apMotivoAnular' + id, text: 'Motivo para anular el respaldo'}),
            nodo('input', {type: 'text', class: 'form-control form-control-sm', id: 'apMotivoAnular' + id, name: 'motivo', maxlength: '300'}),
            nodo('div', {class: 'fp-work-actions'}, [nodo('button', {type: 'submit', class: 'btn btn-outline-secondary btn-sm', text: 'Anular el respaldo'})])]);
        form.addEventListener('submit', function (e) {
            e.preventDefault();
            fp.ocupado(form, async function () {
                fp.quitarErrores(form);
                const r = await fp.enviar(A.ruta('respaldo_anular', id), {motivo: form.elements.motivo.value});
                if (r.ok) {
                    fp.avisar('Respaldo anulado: el archivo se conserva con su motivo.', 'exito');
                    estado.validacion = null;   // anular no cambia la versión: sin esto quedaría la validación con el respaldo (REV-U2-3)
                    await cargar('revisar');
                    return;
                }
                fallo(r, form);
            });
        });
        item.appendChild(form);
        form.elements.motivo.focus();
    });

    formRespaldo.elements.archivo.addEventListener('change', function () { claveros.respaldo.renovar(); });
    formRespaldo.addEventListener('submit', function (evento) {
        evento.preventDefault();
        fp.ocupado(formRespaldo, async function () {
            fp.quitarErrores(formRespaldo);
            const archivo = formRespaldo.elements.archivo.files[0];
            const problema = A.revisarArchivo(archivo, limites.respaldo, limites.peticion);
            if (problema) {
                fp.pintarErrores(formRespaldo, {archivo: [problema]});
                fp.avisar('No se subió el respaldo: ' + problema, 'error');
                return;
            }
            const r = await fp.subir(A.ruta('respaldos', apertura().id), {archivo: archivo, descripcion: A.limpio(formRespaldo.elements.descripcion.value)},
                {clavero: claveros.respaldo});
            if (r.ok) {
                const subido = r.datos.respaldo;
                formRespaldo.reset();
                fp.avisar((r.datos.repetido ? 'Ese respaldo ya estaba subido: ' : 'Respaldo subido: ') + subido.nombre + ' (huella ' + subido.sha256.slice(0, 12) + '…).', 'exito');
                estado.validacion = null;
                await cargar('revisar');
                return;
            }
            if (r.codigo === 'clave_usada') claveros.respaldo.renovar();
            const errores = A.erroresDelArchivo(r);
            if (errores.archivo || r.tipo === 'validacion') {
                const sueltos = fp.pintarErrores(formRespaldo, errores);
                fp.avisar(r.tipo === 'grande' ? r.texto : 'No se pudo usar el respaldo: ' + [].concat(errores.archivo || errores.descripcion || []).join(' '), 'error',
                    {detalle: sueltos});
                return;
            }
            fallo(r, formRespaldo);
        });
    });

    function pintarResponsables() {
        const lista = vaciar($('[data-fp-responsables]'));
        const a = apertura();
        if (!a) return;
        [['Creada por', a.creado_por, a.creado_en], ['Enviada a revisión por', a.enviado_por, a.enviado_en],
            ['Revisada por', a.revisado_por, null], ['Confirmada por', a.confirmado_por, a.confirmado_en]].forEach(function (fila) {
            lista.appendChild(nodo('dt', {text: fila[0]}));
            lista.appendChild(nodo('dd', {text: fila[1] ? fila[1] + (fila[2] ? ' · ' + fechaHora(fila[2]) : '') : '—'}));
        });
        if (a.excepcion_respaldo) {
            lista.appendChild(nodo('dt', {text: 'Excepción de respaldo'}));
            lista.appendChild(nodo('dd', {text: A.textoDeExcepcion(a.excepcion_respaldo, fechaHora)}));
        }
    }

    function pintarConfirmar() {
        const seccion = $('[data-fp-bloque="confirmar"]');
        const acciones = puede(), actual = apertura();
        seccion.hidden = !acciones.confirmar;
        if (seccion.hidden) return;
        const ids = A.incompletas(estado.validacion && estado.validacion.advertencias);
        const marcadas = estado.aceptadas;
        const caja = vaciar($('[data-fp-incompletas]'));
        $('[data-campo="incompletos_aceptados"]', formConfirmar).hidden = !ids.length;
        ids.forEach(function (id) {
            const linea = estado.lineas.find(function (l) { return l.id === id; });
            const advertencia = (estado.validacion.advertencias || []).find(function (a) { return a.linea_id === id; });
            caja.appendChild(nodo('div', {class: 'form-check'}, [
                nodo('input', {type: 'checkbox', class: 'form-check-input', id: 'apAceptar' + id, name: 'incompletos_aceptados', value: String(id),
                    checked: marcadas.indexOf(id) !== -1}),
                nodo('label', {class: 'form-check-label', for: 'apAceptar' + id, text: (linea && linea.cuenta ? A.etiquetaDeCuenta(linea.cuenta) + ': ' : '')
                    + (advertencia ? advertencia.texto : '')})]));
        });
        const necesita = A.necesitaExcepcion(actual, estado.detalle && estado.detalle.archivos);
        const excepcion = $('[data-fp-excepcion]', formConfirmar);
        if (!necesita && !formConfirmar.elements.excepcion_respaldo.checked) excepcion.hidden = true;
        if (necesita) excepcion.hidden = false;
        $('[data-fp-motivo-excepcion]', formConfirmar).hidden = !formConfirmar.elements.excepcion_respaldo.checked;
        contarMotivo();
    }

    function contarMotivo() {
        const largo = A.limpio(formConfirmar.elements.excepcion_motivo.value).length;
        $('[data-fp-contador-motivo]', formConfirmar).textContent = largo + ' de ' + A.MOTIVO_EXCEPCION_MIN + ' a ' + A.MOTIVO_EXCEPCION_MAX + ' caracteres';
    }

    formConfirmar.addEventListener('change', function (evento) {
        if (evento.target.name === 'incompletos_aceptados') {
            estado.aceptadas = $$('[name="incompletos_aceptados"]:checked', formConfirmar).map(function (c) { return Number(c.value); });
        }
        if (evento.target.name === 'excepcion_respaldo') {
            $('[data-fp-motivo-excepcion]', formConfirmar).hidden = !evento.target.checked;
            if (evento.target.checked) formConfirmar.elements.excepcion_motivo.focus();
        }
    });
    formConfirmar.elements.excepcion_motivo.addEventListener('input', contarMotivo);

    formConfirmar.addEventListener('submit', function (evento) {
        evento.preventDefault();
        fp.ocupado(formConfirmar, async function () {
            fp.quitarErrores(formConfirmar);
            const campos = formConfirmar.elements;
            const cuerpo = A.cuerpoDeConfirmar({revisado: campos.revisado.checked, nota: campos.nota.value,
                aceptadas: $$('[name="incompletos_aceptados"]:checked', formConfirmar).map(function (c) { return c.value; }),
                excepcion: !$('[data-fp-excepcion]', formConfirmar).hidden && campos.excepcion_respaldo.checked,
                motivo: campos.excepcion_motivo.value});
            const r = await fp.enviar(A.ruta('confirmar', apertura().id), Object.assign({version: apertura().version}, cuerpo),
                {clavero: claveros.confirmar});
            if (r.ok) {
                const a = r.datos.apertura;
                formConfirmar.reset();
                estado.aceptadas = [];
                fp.avisar(r.datos.repetido ? 'La apertura ya estaba confirmada con este mismo envío: no se creó otro asiento.'
                    : 'Apertura confirmada' + (a.asiento ? ': asiento inicial ' + a.asiento.numero + ' del ' + fecha(a.asiento.fecha) + '.' : ' sin asiento (sin saldos).'), 'exito');
                estado.validacion = null;
                await cargar('resultado');
                return;
            }
            if (r.tipo === 'validacion' && r.errores && r.errores.excepcion_respaldo) {
                $('[data-fp-excepcion]', formConfirmar).hidden = false;   // la excepción que el servidor pide (o rechaza)
            }
            if (r.codigo === 'auxiliar_incompleto') {
                const faltan = r.datos.lineas || [], sobran = r.datos.sobran || [];
                await validar();
                fp.avisar(r.texto, 'error', {detalle: [faltan.length ? 'Faltan por aceptar: ' + A.plural(faltan.length, 'cuenta', 'cuentas') + '.' : null,
                    sobran.length ? 'Sobran: ' + A.plural(sobran.length, 'cuenta ya completa', 'cuentas ya completas') + '.' : null].filter(Boolean)});
                return;
            }
            if (r.codigo === 'apertura_confirmada') {
                fp.avisar(r.texto, 'aviso');
                await cargar('resultado');
                return;
            }
            if (r.codigo === 'clave_usada') claveros.confirmar.renovar();
            fallo(r, formConfirmar);
        });
    });

    function envioSimple(formulario, nombre, datos, exito, paso) {
        formulario.addEventListener('submit', function (evento) {
            evento.preventDefault();
            fp.ocupado(formulario, async function () {
                fp.quitarErrores(formulario);
                const r = await fp.enviar(A.ruta(nombre, apertura().id), Object.assign({version: apertura().version}, datos(formulario)));
                if (r.ok) {
                    formulario.reset();
                    estado.validacion = null;
                    fp.avisar(exito, 'exito');
                    if (nombre === 'descartar') {
                        estado.lote = null;
                        estado.captura = null;
                    }
                    await cargar(paso);
                    return;
                }
                fallo(r, formulario);
            });
        });
    }

    envioSimple(formEnviar, 'enviar', function () { return {}; }, 'Apertura enviada a revisión: ya no se edita; quien revisa la confirma o la devuelve.', 'revisar');
    envioSimple(formDevolver, 'devolver', function (f) { return {motivo: f.elements.motivo.value}; }, 'Apertura devuelta a borrador.', 'saldos');
    envioSimple(formDescartar, 'descartar', function (f) { return {motivo: f.elements.motivo.value}; },
        'Apertura descartada: queda en su historia. Ya puedes crear otra.', 'elegir');

    /* La guarda de la importación (P7): su estado y, para quien confirma aperturas (`change_confirmacion_apertura`, la
       acción `confirmar` del rol), el interruptor con su motivo. La versión de la configuración hace de candado. */
    function pintarGuarda(caja) {
        vaciar(caja);
        const config = configuracion();
        if (!X || !config) return;
        const activa = !!config.guarda_importacion;
        const puedeCambiar = !!((funcionesVivas().apertura || funcion).acciones || {}).confirmar;
        const id = 'apGuarda' + caja.dataset.fpGuarda;
        const tarjeta = nodo('section', {class: 'ap-tarjeta', 'data-fp-bloque': 'guarda', 'aria-labelledby': id + 'Titulo'}, [
            nodo('div', {class: 'ap-encabezado'}, [nodo('h3', {id: id + 'Titulo', text: 'Guarda de la importación'}),
                tag(activa ? 'conciliada' : 'pendiente', activa ? 'Encendida' : 'Apagada')]),
            nodo('p', {class: 'ap-nota', text: 'Con la guarda encendida, un comprobante recibido emitido hasta el corte se marca «Incluido en la apertura» y pide confirmación para crear la compra o registrar la retención; uno que respalda la apertura no se incorpora. Así los documentos anteriores al corte no duplican cuentas por pagar, stock ni retenciones.'})]);
        if (puedeCambiar) {
            const form = nodo('form', {novalidate: true, 'data-fp-guarda-form': ''}, [
                nodo('div', {class: 'form-check'}, [nodo('input', {type: 'checkbox', class: 'form-check-input', id: id + 'Activa', name: 'activa', checked: activa}),
                    nodo('label', {class: 'form-check-label', for: id + 'Activa', text: 'Guarda encendida'})]),
                nodo('div', {class: 'form-group'}, [nodo('label', {for: id + 'Motivo', text: 'Motivo del cambio (obligatorio)'}),
                    nodo('input', {type: 'text', class: 'form-control', id: id + 'Motivo', name: 'motivo', maxlength: '300'})]),
                nodo('div', {class: 'fp-work-actions'}, [nodo('button', {type: 'submit', class: 'btn btn-outline-secondary', text: 'Guardar'})])]);
            form.addEventListener('submit', function (evento) {
                evento.preventDefault();
                fp.ocupado(form, async function () {
                    fp.quitarErrores(form);
                    const r = await fp.enviar(X.ruta('guarda'), X.cuerpoDeGuarda(configuracion(), {activa: form.elements.activa.checked,
                        motivo: form.elements.motivo.value}));
                    if (r.ok) {
                        fp.avisar(!r.datos.cambiada ? 'La guarda ya estaba así: no se cambió nada.'
                            : (r.datos.configuracion.guarda_importacion ? 'Guarda de la importación encendida.' : 'Guarda de la importación apagada.'), 'exito');
                        await cargar(estado.paso);
                        return;
                    }
                    fallo(r, form);
                });
            });
            tarjeta.appendChild(form);
        }
        caja.appendChild(tarjeta);
    }

    function pintarRevisar() {
        const actual = apertura();
        if (!actual) return;
        pintarGuarda($('[data-fp-guarda="revisar"]'));
        const acciones = puede();
        $('[data-fp-estado-revisar]').textContent = A.ESTADOS[actual.estado] || actual.estado;
        $('[data-fp-estado-revisar]').setAttribute('data-state', A.TONO[actual.estado] || '');
        pintarValidacion();
        pintarRespaldos();
        pintarResponsables();
        $('[data-fp-bloque="enviar"]').hidden = !acciones.enviar;
        $('[data-fp-bloque="devolver"]').hidden = !acciones.devolver;
        $('[data-fp-bloque="descartar"]').hidden = !acciones.descartar;
        pintarConfirmar();
        const devuelta = ((estado.detalle && estado.detalle.historial) || []).slice().reverse().find(function (e) {
            return e.accion === 'devuelta' || e.accion === 'enviada_revision';
        });
        const caja = vaciar($('[data-fp-aviso-revisar]'));
        if (actual.estado === 'borrador' && devuelta && devuelta.accion === 'devuelta') {
            caja.appendChild(nodo('div', {class: 'alert alert-warning', 'data-fp-devuelta': ''}, [nodo('span', {text: 'Devuelta a borrador por '
                + (devuelta.usuario || '—') + ' el ' + fechaHora(devuelta.fecha) + ': ' + ((devuelta.detalle || {}).motivo || '')})]));
        }
        pintarHistorial($('[data-fp-historial-revisar]'));
    }

    // ---------------------------------------------------------------- 5 · asiento inicial

    function resumenDelEvento(evento) {
        const d = evento.detalle || {};
        const propio = X ? X.textoDelEvento(evento, {importe: importe, fecha: fecha}) : '';
        if (propio) return propio;
        const partes = [];
        if (d.motivo) partes.push('Motivo: ' + d.motivo);
        if (d.nota) partes.push('Nota: ' + d.nota);
        if (d.asiento) partes.push('Asiento ' + d.asiento.numero + ' (debe ' + importe(d.asiento.debe) + ', haber ' + importe(d.asiento.haber) + ')');
        if (d.respaldos !== undefined) partes.push(A.plural(d.respaldos, 'respaldo vigente', 'respaldos vigentes'));
        if (d.excepcion_respaldo) partes.push(A.textoDeExcepcion(d.excepcion_respaldo, fechaHora));
        if (d.nombre) partes.push(d.nombre);
        if (d.altas !== undefined) partes.push(d.altas + ' altas, ' + d.cambios + ' cambios, ' + d.retiradas + ' retiradas');
        if ((d.incompletos_aceptados || []).length) partes.push(A.plural(d.incompletos_aceptados.length, 'cuenta aceptada incompleta', 'cuentas aceptadas incompletas'));
        if (X && d.auxiliares) partes.push(X.textoDeLosAuxiliares(d.auxiliares, importe));
        if (X && d.kardex) partes.push(X.textoDelKardex(d.kardex, fecha, importe));
        return partes.join(' · ');
    }

    function pintarHistorial(lista) {
        if (!lista) return;
        vaciar(lista);
        ((estado.detalle && estado.detalle.historial) || []).slice().reverse().forEach(function (e) {
            const nombre = e.accion === 'importada' && (e.detalle || {}).tipo === 'auxiliares' ? 'Archivo del detalle subido'
                : A.ACCIONES_DEL_HISTORIAL[e.accion] || (X && X.ACCIONES_DEL_HISTORIAL[e.accion]) || e.accion;
            lista.appendChild(nodo('li', {'data-accion': e.accion}, [nodo('b', {text: nombre}),
                nodo('small', {text: (e.usuario || '—') + ' · ' + fechaHora(e.fecha)}),
                resumenDelEvento(e) ? nodo('small', {text: resumenDelEvento(e)}) : null]));
        });
    }

    /* `accion`: la de escritura que exige el enlace (FpApertura.siguientePaso), para no ofrecer «Registrar» a Consulta. */
    function siguiente(codigo, pagina, texto, accion) {
        const f = funcionesVivas()[codigo] || funciones[codigo] || {};
        const destino = A.siguientePaso(f, accion);
        return nodo('li', {}, destino.enlace ? [nodo('a', {href: fp.paginaUrl(pagina), text: texto})]
            : [nodo('span', {text: texto + ': '}), nodo('small', {text: destino.nota})]);
    }

    function pintarResultado() {
        const caja = vaciar($('[data-fp-resultado]'));
        const vigente = estado.datos && estado.datos.vigente;
        const actual = apertura();
        vaciar($('[data-fp-guarda="resultado"]'));
        if (!vigente) return;
        pintarGuarda($('[data-fp-guarda="resultado"]'));
        const confirmada = actual && actual.id === vigente.id ? actual : null;
        const asiento = vigente.asiento;
        const cifras = nodo('div', {class: 'fp-work-stats ap-cifras'}, asiento ? [cifra('Asiento inicial', asiento.numero),
            cifra('Fecha', fecha(asiento.fecha)), cifra('Debe', importe(asiento.debe)), cifra('Haber', importe(asiento.haber))]
            : [cifra('Asiento inicial', 'ninguno'), cifra('Fecha de corte', fecha(vigente.fecha_corte))]);
        caja.appendChild(cifras);
        if (confirmada && confirmada.excepcion_respaldo) {
            caja.appendChild(nodo('div', {class: 'alert alert-warning', 'data-fp-excepcion-confirmada': ''}, [nodo('span', {text: A.textoDeExcepcion(confirmada.excepcion_respaldo, fechaHora)})]));
        }
        const consulta = A.consultaDelDiario(asiento ? {asiento: asiento} : vigente);
        caja.appendChild(nodo('div', {class: 'fp-work-actions'}, [
            asiento ? nodo('a', {class: 'btn btn-primary', href: fp.paginaUrl('asiento', {id: asiento.id}), text: 'Ver el asiento inicial'}) : null,
            nodo('a', {class: 'btn btn-outline-secondary', href: fp.paginaUrl('diario', {}, consulta), text: 'Libro diario del corte'}),
            nodo('a', {class: 'btn btn-outline-secondary', href: fp.paginaUrl('mayor', {}, consulta), text: 'Libro mayor'}),
            nodo('a', {class: 'btn btn-outline-secondary', href: fp.paginaUrl('balance', {}, consulta), text: 'Balance de comprobación'})]));
        caja.appendChild(nodo('div', {class: 'ap-rejilla'}, [
            nodo('section', {class: 'ap-tarjeta'}, [nodo('h3', {text: 'Lo que sigue'}), nodo('ul', {class: 'ap-lista'}, [
                siguiente('cartera_inicial', 'cartera', 'Cobrar o pagar la cartera inicial'),
                siguiente('historico', 'historico', 'Documentos anteriores al corte (respaldo y detalle, sin duplicar)'),
                siguiente('asientos_manuales', 'asiento_nuevo', 'Registrar un asiento manual', 'registrar')]),
                nodo('p', {class: 'ap-nota', text: 'Las ventas, compras y cobros ordinarios todavía no generan asientos: los rangos posteriores al corte salen provisionales.'})]),
            nodo('section', {class: 'ap-tarjeta'}, [nodo('h3', {text: 'Cobertura de la apertura'}), tablaDeCobertura(estado.datos.cobertura)])]));
        if (confirmada) {
            caja.appendChild(nodo('section', {class: 'ap-tarjeta'}, [nodo('h3', {text: 'Responsables y respaldo'}),
                nodo('p', {text: 'Revisada por ' + (confirmada.revisado_por || '—') + ' y confirmada por ' + (confirmada.confirmado_por || '—') + ' el '
                    + fechaHora(confirmada.confirmado_en) + '. ' + A.plural(A.respaldosVigentes(estado.detalle && estado.detalle.archivos).length,
                    'respaldo vigente', 'respaldos vigentes') + '.'})]));
        }
        pintarHistorial($('[data-fp-historial]'));
    }

    // ---------------------------------------------------------------- arranque

    cargar();
}());
