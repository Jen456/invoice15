/* «Plan de cuentas» (recorrido contable, paquete U1). Pantalla funcional: el diseño lo hace Codex después.
   API que consume (bajo /contabilidad/api/): GET, POST cuentas/ · PATCH cuentas/<id>/ · POST cuentas/clasificar/.
   Todo lo común sale de window.FpContable (static/contabilidad/js/api.js): empresa en la consulta y en el cuerpo, CSRF,
   archivos, respuestas que no son JSON, 409, errores por campo, claves de envío y formato de importes y fechas. Aquí no se
   llama a fetch ni se vuelve a escribir nada de eso. La lógica sin DOM (árbol, filtros, qué se envía) está en
   cuentas_comun.js (window.FpCuentas).

   - La lista completa se lee una vez (GET cuentas/, sin paginar: el árbol y el formulario la necesitan entera) y otra
     después de cada cambio guardado. La búsqueda la hace el servidor (GET cuentas/?q=): de su respuesta se toman los ids
     que coinciden (sin los grupos que añade, FpCuentas.coincidencias) y se pintan con sus antepasados.
   - Alta: POST cuentas/ con su clave (la misma en cada reintento). La API no recibe la clase ni el auxiliar en el alta:
     si se eligieron, van en un PATCH con la versión de la cuenta recién creada. Si ese PATCH no se acepta, la cuenta ya
     existe y el formulario pasa a editarla, con lo elegido todavía puesto.
   - Cambio: PATCH cuentas/<id>/ con la versión que se leyó y solo lo que cambió. 409 `version` trae la cuenta como está:
     se ofrece cargarla, sin pisar lo escrito.
   - Clasificar un grupo con sus descendientes sin clase: POST cuentas/clasificar/.
   - `?cuenta=<id>` abre esa cuenta (la apertura enlaza aquí cuando a una cuenta le falta la clase o el auxiliar) y `?q=`
     abre con esa búsqueda. */
(function () {
    'use strict';
    const fp = window.FpContable;
    const raiz = document.getElementById('fpCuentas');
    const C = window.FpCuentas;
    if (!fp || !raiz || !C) return;

    const funciones = fp.pagina.funciones || {};
    const delPlan = (funciones.plan_cuentas || {}).acciones || {};
    const deImportar = (funciones.importar_cuentas || {}).acciones || {};
    const $ = function (selector) { return raiz.querySelector(selector); };
    const cargando = $('[data-fp-cargando]'), lista = $('[data-fp-lista]'), editor = $('[data-fp-editor]');
    const cuerpo = $('[data-fp-filas]'), vacio = $('[data-fp-vacio]'), sinResultados = $('[data-fp-sin-resultados]');
    const tabla = $('[data-fp-tabla]'), conteo = $('[data-fp-conteo]'), cifras = $('[data-fp-resumen]');
    const formCuenta = $('[data-fp-cuenta]'), formClasificar = $('[data-fp-clasificar]'), formBuscar = $('[data-fp-buscar]');
    const mensajeDelEditor = $('[data-fp-editor-mensaje]');
    const botonNueva = $('[data-accion="nueva"]'), enlaceImportar = $('[data-accion="importar"]');
    const campos = formCuenta.elements;

    function etiquetas(select) {
        const mapa = {};
        Array.prototype.forEach.call(select.options, function (o) { mapa[o.value] = o.textContent.trim(); });
        return mapa;
    }
    const CLASES = etiquetas(campos.clase), AUXILIARES = etiquetas(campos.auxiliar);

    const estado = {
        cuentas: [], filas: [], porId: new Map(), plegadas: new Set(), coincidencias: null, q: '', filtro: 'activas',
        puede: {crear: false, editar: false, importar: false}, editando: null, primeraCarga: true, nodos: new Map(),
        formulariosNuevos: 0
    };
    const claveroDelAlta = fp.clavero(fp.pagina.clave_sugerida);

    // ---------------------------------------------------------------- lectura

    async function leerLista() {
        const r = await fp.leer(C.ruta('cuentas'));
        if (!r.ok) return r;
        const capacidades = r.datos.capacidades || {};
        estado.cuentas = r.datos.cuentas || [];
        estado.porId = new Map(estado.cuentas.map(function (c) { return [c.id, c]; }));
        estado.filas = C.arbol(estado.cuentas);
        // Lo que dicen las capacidades de la página (licencia y rol) y las de la respuesta: las dos tienen que dejarlo.
        estado.puede = {crear: !!(delPlan.crear && capacidades.crear), editar: !!(delPlan.editar && capacidades.editar),
            importar: !!(deImportar.importar && capacidades.importar)};
        if (estado.primeraCarga) estado.plegadas = C.plegadasAlEmpezar(estado.filas);
        return r;
    }

    async function buscar(q) {
        estado.q = q;
        if (!q) {
            estado.coincidencias = null;
            return {ok: true};
        }
        const r = await fp.leer(C.ruta('cuentas'), {q: q});
        // Lo que coincide, sin los grupos que el servidor añade para el árbol (los vuelve a poner `seleccion` si lo que
        // cuelga de ellos pasa el filtro).
        if (r.ok) estado.coincidencias = C.coincidencias(r.datos.cuentas, q);
        return r;
    }

    function recordarEnLaUrl() {
        try {
            const consulta = {};
            if (estado.q) consulta.q = estado.q;
            if (estado.editando && estado.editando.id) consulta.cuenta = estado.editando.id;
            window.history.replaceState(null, '', fp.paginaUrl('cuentas', {}, consulta));
        } catch (_) { /* sin historial (vista incrustada): no pasa nada */ }
    }

    async function recargar() {
        const r = await leerLista();
        if (!r.ok) {
            fp.avisarDe(r);
            return false;
        }
        if (estado.q) {
            const b = await buscar(estado.q);
            if (!b.ok) fp.avisarDe(b);
        }
        pintarTodo();
        return true;
    }

    // ---------------------------------------------------------------- el árbol

    function tag(texto, estadoVisual) {
        return fp.nodo('span', {class: 'fp-work-tag', 'data-state': estadoVisual || null, text: texto});
    }

    function celda(etiqueta, hijos, extra) {
        return fp.nodo('td', Object.assign({'data-label': etiqueta}, extra || {}), hijos);
    }

    function filaDe(f) {
        const c = f.cuenta;
        const codigo = fp.nodo('span', {class: 'fp-cuentas-codigo'});
        if (f.hijas.length) {
            const plegada = estado.plegadas.has(c.id);
            codigo.appendChild(fp.nodo('button', {type: 'button', class: 'btn btn-link btn-sm fp-cuentas-plegar',
                'aria-expanded': plegada ? 'false' : 'true', 'data-plegar': c.id,
                'aria-label': (plegada ? 'Desplegar ' : 'Plegar ') + c.codigo + ' ' + c.nombre,
                text: plegada ? '▸' : '▾'}));
        } else {
            codigo.appendChild(fp.nodo('span', {class: 'fp-cuentas-hoja', 'aria-hidden': 'true'}));
        }
        codigo.appendChild(fp.nodo('code', {text: c.codigo}));
        const td = celda('Código', [codigo], {class: 'fp-cuentas-sangria'});
        td.style.setProperty('--fp-nivel', String(Math.min(f.nivel, 8)));   // la sangría del nivel (cuentas.css)
        const clase = c.clase ? tag(CLASES[c.clase] || c.clase)
            : tag('Sin clase', c.tipo === 'movimiento' && c.activa ? 'pendiente' : null);
        const auxiliar = c.tipo === 'grupo' ? fp.nodo('span', {class: 'text-muted', text: '—'})
            : (c.auxiliar ? tag(AUXILIARES[c.auxiliar] || c.auxiliar) : fp.nodo('span', {class: 'text-muted', text: 'Sin auxiliar'}));
        const acciones = [];
        if (estado.puede.editar) {
            acciones.push(fp.nodo('button', {type: 'button', class: 'btn btn-outline-secondary btn-sm', 'data-editar': c.id,
                'aria-label': 'Editar la cuenta ' + c.codigo + ' ' + c.nombre, text: 'Editar'}));
        }
        if (estado.puede.crear && c.tipo === 'grupo') {
            acciones.push(fp.nodo('button', {type: 'button', class: 'btn btn-outline-secondary btn-sm', 'data-nueva-en': c.id,
                'aria-label': 'Nueva cuenta dentro de ' + c.codigo + ' ' + c.nombre, text: 'Añadir dentro'}));
        }
        return fp.nodo('tr', {'data-cuenta': c.id, 'data-tipo': c.tipo, 'data-nivel': f.nivel,
            'data-activa': c.activa ? 'true' : 'false'}, [
            td,
            celda('Nombre', [c.nombre]),
            celda('Tipo', [tag(C.TIPOS[c.tipo] || c.tipo)]),
            celda('Clase', [clase]),
            celda('Auxiliar', [auxiliar]),
            celda('Estado', [c.activa ? tag('Activa', 'completada') : tag('Inactiva', 'descartada')]),
            celda('Acciones', [fp.nodo('span', {class: 'fp-cuentas-acciones'}, acciones)])
        ]);
    }

    function pintarCifras() {
        const r = C.resumen(estado.cuentas);
        while (cifras.firstChild) cifras.removeChild(cifras.firstChild);
        [['Cuentas', r.total, null], ['Grupos', r.grupos, null], ['De movimiento', r.movimiento, null],
            ['De movimiento sin clase', r.sin_clase, r.sin_clase
                ? 'Si una línea de la apertura va a una cuenta sin clase, la apertura no se envía a revisión.' : null],
            ['Inactivas', r.inactivas, null]].forEach(function (cifra) {
            cifras.appendChild(fp.nodo('div', {'data-cifra': cifra[0]}, [
                fp.nodo('span', {text: cifra[0]}), fp.nodo('strong', {text: String(cifra[1])}),
                cifra[2] ? fp.nodo('small', {text: cifra[2]}) : null]));
        });
    }

    function pintarArbol() {
        while (cuerpo.firstChild) cuerpo.removeChild(cuerpo.firstChild);
        estado.nodos = new Map();
        estado.filas.forEach(function (f) {
            const tr = filaDe(f);
            estado.nodos.set(f.cuenta.id, tr);
            cuerpo.appendChild(tr);
        });
        aplicarVisibilidad();
    }

    function aplicarVisibilidad() {
        const elegidas = C.seleccion(estado.filas, estado.filtro, estado.coincidencias);
        const desplegarTodo = !!estado.coincidencias || estado.filtro === 'sin_clase' || estado.filtro === 'inactivas';
        const ver = new Set(C.visibles(estado.filas, elegidas, estado.plegadas, desplegarTodo));
        estado.nodos.forEach(function (tr, id) {
            tr.hidden = !ver.has(id);
            const boton = tr.querySelector('[data-plegar]');
            if (boton) {
                const plegada = estado.plegadas.has(id) && !desplegarTodo;
                const c = estado.porId.get(id);
                boton.setAttribute('aria-expanded', plegada ? 'false' : 'true');
                boton.setAttribute('aria-label', (plegada ? 'Desplegar ' : 'Plegar ') + c.codigo + ' ' + c.nombre);
                boton.textContent = plegada ? '▸' : '▾';
                boton.disabled = desplegarTodo;
            }
        });
        const hay = estado.cuentas.length > 0;
        vacio.hidden = hay;
        tabla.hidden = !hay || ver.size === 0;
        sinResultados.hidden = !hay || ver.size > 0;
        // Con una búsqueda se ven las que coinciden y pasan el filtro, y los grupos de los que cuelgan: se dice así.
        conteo.textContent = !hay || !ver.size ? '' : estado.coincidencias
            ? '«' + estado.q + '»: se ven ' + C.plural(ver.size, 'cuenta', 'cuentas')
                + ', las que coinciden y los grupos de los que cuelgan.'
            : 'Se ven ' + C.plural(ver.size, 'cuenta', 'cuentas') + ' de ' + estado.cuentas.length + '.';
    }

    function pintarTodo() {
        cargando.hidden = true;
        lista.hidden = false;
        botonNueva.hidden = !estado.puede.crear;
        enlaceImportar.hidden = !estado.puede.importar;
        enlaceImportar.setAttribute('href', fp.paginaUrl('cuentas_importar'));
        pintarCifras();
        pintarArbol();
    }

    function mostrarCuenta(id) {
        const f = estado.filas.find(function (x) { return x.cuenta.id === id; });
        if (!f) return null;
        f.antepasados.forEach(function (a) { estado.plegadas.delete(a); });
        aplicarVisibilidad();
        estado.nodos.forEach(function (tr) { tr.removeAttribute('aria-current'); });
        const tr = estado.nodos.get(id);
        if (tr) {
            tr.setAttribute('aria-current', 'true');
            if (tr.scrollIntoView) tr.scrollIntoView({block: 'center'});
        }
        return tr;
    }

    // ---------------------------------------------------------------- el formulario de una cuenta

    function opcionesDelPadre(editadaId, elegido) {
        const select = campos.padre_id;
        while (select.options.length > 1) select.remove(1);
        C.opcionesDePadre(estado.cuentas, editadaId).forEach(function (g) {
            const texto = g.codigo + ' · ' + g.nombre + (g.activa ? '' : ' (inactiva)');
            select.appendChild(fp.nodo('option', {value: String(g.id), text: texto}));
        });
        select.value = elegido === null || elegido === undefined ? '' : String(elegido);
        if (select.value !== (elegido === null || elegido === undefined ? '' : String(elegido))) select.value = '';
    }

    function alCambiarElTipo() {
        const grupo = campos.tipo.value === 'grupo';
        if (grupo) campos.auxiliar.value = '';
        campos.auxiliar.disabled = grupo;
        $('[data-fp-ayuda-auxiliar]').textContent = grupo ? 'Los grupos no llevan auxiliar.'
            : 'Qué detalle explica su saldo en la apertura (facturas por cobrar, productos, cuentas bancarias…). Solo en cuentas de movimiento.';
        alCambiarElAuxiliar();
    }

    function alCambiarElAuxiliar() {
        const c = estado.editando;
        const cambia = !!(c && c.id) && (campos.auxiliar.value || '') !== (c.auxiliar || '');
        $('[data-fp-motivo]').hidden = !cambia;
    }

    function leerFormulario() {
        return {codigo: campos.codigo.value, nombre: campos.nombre.value, tipo: campos.tipo.value,
            padre_id: campos.padre_id.value, clase: campos.clase.value, auxiliar: campos.auxiliar.disabled ? '' : campos.auxiliar.value,
            activa: campos.activa.checked, motivo: campos.motivo.value};
    }

    function abrirEditor(cuenta, opciones) {
        const o = opciones || {};
        const nueva = !cuenta || !cuenta.id;
        estado.editando = nueva ? {id: null} : Object.assign({}, cuenta);
        fp.quitarErrores(formCuenta);
        fp.quitarErrores(formClasificar);
        fp.avisar('', null, {caja: mensajeDelEditor});
        if (!o.conservarAviso) fp.avisar('');   // el aviso de la acción anterior ya no es de esta cuenta
        if (nueva && !o.conservar && estado.formulariosNuevos++) claveroDelAlta.renovar();   // otro formulario, otra clave
        if (!o.conservar) {
            formCuenta.reset();
            campos.codigo.value = nueva ? '' : cuenta.codigo;
            campos.nombre.value = nueva ? '' : cuenta.nombre;
            campos.tipo.value = nueva ? (o.tipo || 'movimiento') : cuenta.tipo;
            campos.clase.value = nueva ? (o.clase || '') : (cuenta.clase || '');
            campos.auxiliar.value = nueva ? '' : (cuenta.auxiliar || '');
            campos.activa.checked = nueva ? true : !!cuenta.activa;
        }
        opcionesDelPadre(nueva ? null : cuenta.id, o.conservar ? (campos.padre_id.value || null)
            : (nueva ? (o.padre_id || null) : cuenta.padre_id));
        campos.codigo.readOnly = !nueva;
        $('[data-fp-ayuda-codigo]').textContent = nueva ? 'Hasta 30 caracteres. No se cambia después del alta.'
            : 'El código no se cambia: si hace falta otro, crea otra cuenta y desactiva esta.';
        $('[data-fp-activa]').hidden = nueva;
        $('[data-fp-editor-titulo]').textContent = nueva ? 'Nueva cuenta' : 'Editar ' + cuenta.codigo + ' · ' + cuenta.nombre;
        $('[data-fp-editor-ayuda]').textContent = nueva
            ? 'El código es único en la empresa (sin distinguir mayúsculas). La clase y el auxiliar se pueden declarar ahora o después.'
            : (cuenta.hijas ? 'Tiene ' + C.plural(cuenta.hijas, 'cuenta hija', 'cuentas hijas') + ': sigue siendo grupo mientras las tenga.' : '');
        $('[data-fp-version]').textContent = nueva ? '' : 'Versión ' + cuenta.version + ' de la cuenta.';
        $('[data-fp-guardar]').textContent = nueva ? 'Crear la cuenta' : 'Guardar los cambios';
        formClasificar.hidden = nueva || cuenta.tipo !== 'grupo' || !estado.puede.editar;
        if (!formClasificar.hidden) formClasificar.elements.clase.value = cuenta.clase || 'activo';
        alCambiarElTipo();
        editor.hidden = false;
        recordarEnLaUrl();
        if (!o.sinFoco) {
            const titulo = $('[data-fp-editor-titulo]');
            if (editor.scrollIntoView) editor.scrollIntoView({block: 'start'});
            titulo.focus();
        }
    }

    function cerrarEditor() {
        const id = estado.editando && estado.editando.id;
        estado.editando = null;
        editor.hidden = true;
        fp.quitarErrores(formCuenta);
        recordarEnLaUrl();
        const boton = id ? raiz.querySelector('[data-editar="' + id + '"]') : botonNueva;
        if (boton && !boton.hidden && boton.focus) boton.focus();
    }

    function avisarEnElEditor(texto, tipo, opciones) {
        return fp.avisar(texto, tipo, Object.assign({caja: mensajeDelEditor}, opciones || {}));
    }

    /* Una respuesta que no fue un éxito, en el formulario `formulario`: los errores junto a su campo, lo escrito se
       conserva. `prefijo`: lo que ya pasó (por ejemplo, la cuenta se creó pero no su clase). */
    function fallo(r, formulario, prefijo) {
        const antes = prefijo ? prefijo + ' ' : '';
        if (r.tipo === 'validacion') {
            const sueltos = fp.pintarErrores(formulario, r.errores);
            avisarEnElEditor(antes + r.texto, 'error', {detalle: sueltos});
            return;
        }
        const actual = r.datos && r.datos.cuenta;
        if (r.tipo === 'version' && actual) {
            const caja = avisarEnElEditor(antes + r.texto, 'error', {detalle: ['Ahora: ' + describir(actual) + '.']});
            caja.appendChild(fp.nodo('button', {type: 'button', class: 'btn btn-outline-secondary d-block mt-2',
                text: 'Cargar la cuenta como está ahora', onclick: function () {
                    abrirEditor(actual);
                    recargar();
                }}));
            return;
        }
        if (r.tipo === 'conflicto' && r.codigo === 'clave_usada') {
            avisarEnElEditor(antes + r.texto, 'error', {recargar: true});
            return;
        }
        if (r.tipo === 'conflicto') {
            const detalle = [];
            if (r.codigo === 'cuenta_con_detalle' && r.datos) {
                detalle.push('Detalle que depende del auxiliar: ' + C.plural(r.datos.auxiliares || 0, 'auxiliar vigente de la apertura',
                    'auxiliares vigentes de la apertura') + ' y ' + C.plural(r.datos.lineas_con_tercero || 0,
                    'línea del libro con tercero', 'líneas del libro con tercero') + '.');
            }
            if (r.codigo === 'ejercicio_cerrado' && r.datos && r.datos.ejercicios) {
                detalle.push('Ejercicios cerrados con movimientos de la cuenta: ' + r.datos.ejercicios.join(', ') + '.');
            }
            avisarEnElEditor(antes + r.texto, 'error', {detalle: detalle});
            return;
        }
        if (r.tipo === 'no_existe') {
            avisarEnElEditor(antes + r.texto, 'error');
            recargar();
            return;
        }
        fp.avisarDe(r, {caja: mensajeDelEditor, detalle: prefijo ? [prefijo] : undefined});
    }

    function describir(c) {
        return c.codigo + ' · ' + c.nombre + ', ' + (C.TIPOS[c.tipo] || c.tipo).toLowerCase() + ', '
            + (c.clase ? CLASES[c.clase] || c.clase : 'sin clase') + (c.tipo === 'movimiento'
            ? ', ' + (c.auxiliar ? AUXILIARES[c.auxiliar] || c.auxiliar : 'sin auxiliar') : '')
            + (c.activa ? '' : ', inactiva') + ' (versión ' + c.version + ')';
    }

    async function crear(valores) {
        const r = await fp.enviar(C.ruta('cuentas'), C.datosDelAlta(valores), {clavero: claveroDelAlta});
        if (!r.ok) {
            fallo(r, formCuenta);
            return;
        }
        const creada = r.datos.cuenta;
        const resto = C.clasificacionDelAlta(valores);
        // Desde aquí la cuenta existe: el formulario pasa a editarla (un segundo envío no debe intentar otra alta).
        estado.editando = Object.assign({}, creada);
        if (Object.keys(resto).length) {
            const r2 = await fp.enviar(C.ruta('cuenta', creada.id), Object.assign({version: creada.version}, resto),
                {metodo: 'PATCH'});
            if (!r2.ok) {
                await recargar();
                abrirEditor(estado.porId.get(creada.id) || creada, {conservar: true, sinFoco: true});
                fallo(r2, formCuenta, 'La cuenta ' + creada.codigo + ' se creó, pero no se guardó su clase o su auxiliar.');
                return;
            }
        }
        cerrarEditor();
        await recargar();
        mostrarCuenta(creada.id);
        fp.avisar(r.datos.repetido ? 'La cuenta ' + creada.codigo + ' ya estaba creada con este mismo envío: no se duplicó.'
            : 'Cuenta ' + creada.codigo + ' · ' + creada.nombre + ' creada.', 'exito');
    }

    async function guardar(cuenta, valores) {
        const datos = C.cambios(cuenta, valores);
        if (!Object.keys(datos).length) {
            avisarEnElEditor('No hay cambios que guardar.', 'info');
            return;
        }
        const r = await fp.enviar(C.ruta('cuenta', cuenta.id), Object.assign({version: cuenta.version}, datos), {metodo: 'PATCH'});
        if (!r.ok) {
            fallo(r, formCuenta);
            return;
        }
        const guardada = r.datos.cuenta;
        const avisos = (r.datos.avisos || []).map(function (a) { return typeof a === 'string' ? a : a.texto; }).filter(Boolean);
        cerrarEditor();
        await recargar();
        mostrarCuenta(guardada.id);
        fp.avisar('Cuenta ' + guardada.codigo + ' guardada.', avisos.length ? 'aviso' : 'exito', {detalle: avisos});
    }

    formCuenta.addEventListener('submit', function (evento) {
        evento.preventDefault();
        const valores = leerFormulario();
        const cuenta = estado.editando;
        if (!cuenta) return;
        fp.ocupado(formCuenta, function () {
            fp.quitarErrores(formCuenta);
            avisarEnElEditor('');
            return cuenta.id ? guardar(cuenta, valores) : crear(valores);
        });
    });
    campos.tipo.addEventListener('change', function () {
        // De grupo otra vez a movimiento: el auxiliar vuelve al que se leyó (al pasar a grupo se vació). Sin esto, guardar
        // después otro cambio mandaría `auxiliar: ''` y el servidor se lo quitaría (o respondería cuenta_con_detalle).
        // abrirEditor llama a alCambiarElTipo directamente: allí no hay nada que devolver.
        if (campos.tipo.value === 'movimiento' && campos.auxiliar.disabled && estado.editando && estado.editando.id) {
            campos.auxiliar.value = estado.editando.auxiliar || '';
        }
        alCambiarElTipo();
    });
    campos.auxiliar.addEventListener('change', alCambiarElAuxiliar);
    $('[data-accion="cancelar"]').addEventListener('click', cerrarEditor);

    formClasificar.addEventListener('submit', function (evento) {
        evento.preventDefault();
        const cuenta = estado.editando;
        if (!cuenta || !cuenta.id) return;
        const clase = formClasificar.elements.clase.value;
        const incluir = formClasificar.elements.incluir_descendientes.checked;
        fp.ocupado(formClasificar, async function () {
            fp.quitarErrores(formClasificar);
            avisarEnElEditor('');
            const r = await fp.enviar(C.ruta('clasificar'), {cuenta_id: cuenta.id, version: cuenta.version, clase: clase,
                incluir_descendientes: incluir});
            if (!r.ok) {
                fallo(r, formClasificar);
                return;
            }
            const n = r.datos.clasificadas;
            await recargar();
            abrirEditor(estado.porId.get(r.datos.cuenta.id) || r.datos.cuenta, {sinFoco: true});
            avisarEnElEditor(n ? C.plural(n, 'cuenta recibió', 'cuentas recibieron') + ' la clase ' + (CLASES[clase] || clase) + '.'
                : 'Ninguna cuenta cambió: el grupo ya tenía esa clase y sus descendientes ya tenían la suya.', n ? 'exito' : 'info');
        });
    });

    // ---------------------------------------------------------------- búsqueda, filtro, plegar y botones

    formBuscar.addEventListener('submit', function (evento) {
        evento.preventDefault();
        const q = C.limpio(formBuscar.elements.q.value);
        estado.filtro = formBuscar.elements.filtro.value;
        fp.ocupado(formBuscar, async function () {
            const r = await buscar(q);
            if (!r.ok) {
                fp.avisarDe(r);
                return;
            }
            fp.avisar('');
            recordarEnLaUrl();
            aplicarVisibilidad();
        });
    });
    formBuscar.elements.filtro.addEventListener('change', function () {
        estado.filtro = formBuscar.elements.filtro.value;
        aplicarVisibilidad();
    });
    $('[data-accion="limpiar"]').addEventListener('click', function () {
        formBuscar.elements.q.value = '';
        formBuscar.elements.filtro.value = 'activas';
        estado.filtro = 'activas';
        estado.q = '';
        estado.coincidencias = null;
        recordarEnLaUrl();
        aplicarVisibilidad();
        formBuscar.elements.q.focus();
    });
    $('[data-accion="desplegar"]').addEventListener('click', function () {
        estado.plegadas = new Set();
        aplicarVisibilidad();
    });
    $('[data-accion="plegar"]').addEventListener('click', function () {
        estado.plegadas = new Set(estado.filas.filter(function (f) { return f.hijas.length; }).map(function (f) { return f.cuenta.id; }));
        aplicarVisibilidad();
    });
    botonNueva.addEventListener('click', function () { abrirEditor(null); });
    cuerpo.addEventListener('click', function (evento) {
        const plegar = evento.target.closest('[data-plegar]');
        if (plegar) {
            const id = Number(plegar.getAttribute('data-plegar'));
            if (estado.plegadas.has(id)) estado.plegadas.delete(id); else estado.plegadas.add(id);
            aplicarVisibilidad();
            plegar.focus();
            return;
        }
        const editar = evento.target.closest('[data-editar]');
        if (editar) {
            const cuenta = estado.porId.get(Number(editar.getAttribute('data-editar')));
            if (cuenta) abrirEditor(cuenta);
            return;
        }
        const dentro = evento.target.closest('[data-nueva-en]');
        if (dentro) {
            const grupo = estado.porId.get(Number(dentro.getAttribute('data-nueva-en')));
            if (grupo) abrirEditor(null, {padre_id: grupo.id, clase: grupo.clase});
        }
    });

    // ---------------------------------------------------------------- arranque

    (async function () {
        if (!(fp.pagina.acceso && fp.pagina.acceso.acciones && fp.pagina.acceso.acciones.ver)) {
            cargando.hidden = true;   // la base ya dice arriba por qué no se puede usar
            return;
        }
        let consulta = {};
        try {
            consulta = Object.fromEntries(new URLSearchParams(window.location.search));
        } catch (_) { consulta = {}; }
        const r = await leerLista();
        estado.primeraCarga = false;
        if (!r.ok) {
            cargando.textContent = 'No se pudo cargar el plan de cuentas.';
            fp.avisarDe(r);
            return;
        }
        if (consulta.q) {
            formBuscar.elements.q.value = consulta.q;
            const b = await buscar(C.limpio(consulta.q));
            if (!b.ok) fp.avisarDe(b);
        }
        pintarTodo();
        const pedida = Number(consulta.cuenta);
        if (pedida) {
            const cuenta = estado.porId.get(pedida);
            if (!cuenta) {
                fp.avisar('La cuenta pedida no existe o es de otra empresa.', 'aviso');
            } else {
                mostrarCuenta(pedida);
                if (estado.puede.editar) abrirEditor(cuenta);
            }
        }
    }());
}());
