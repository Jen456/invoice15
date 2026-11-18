/* «Importar el plan de cuentas» (recorrido contable, paquete U1). Pantalla funcional: el diseño lo hace Codex después.
   API que consume (bajo /contabilidad/api/): POST cuentas/importar/ · GET cuentas/importar/<id>/ · POST cuentas/importar/<id>/mapeo/ · POST cuentas/importar/<id>/confirmar/.
   Todo lo común sale de window.FpContable (static/contabilidad/js/api.js): empresa en la consulta y en el cuerpo, CSRF,
   archivos, respuestas que no son JSON, 409, errores por campo, claves de envío y formato de importes y fechas. Aquí no se
   llama a fetch ni se vuelve a escribir nada de eso. La lógica sin DOM está en cuentas_comun.js (window.FpCuentas).

   - Subir: `fp.subir` con el archivo y su clave (nueva al elegir otro archivo; la misma al reintentar). Un archivo
     rechazado (400 `formato`, `archivo_grande`, `demasiadas_filas`, `validacion` sin archivo; 413 de nginx) pinta su error
     junto al campo, sale de `errores.archivo`, y no se toca nada más: el archivo elegido, el lote que ya se veía y las
     columnas siguen como estaban.
   - El lote queda en la URL (`?lote=<id>`): al volver a cargar la página se lee con GET cuentas/importar/<id>/.
   - Columnas: un select por dato con los encabezados del archivo; la vista previa la recalcula el servidor. Con una
     columna cambiada y sin aplicar no se confirma (se confirmaría con las columnas guardadas, no con las que se ven).
   - Confirmar: `duplicadas` (omitir o actualizar el nombre, este solo con `change_cuenta`) y su propia clave. Con filas
     en error no se puede: la pantalla lo dice y el servidor lo vuelve a comprobar contra el plan de ese momento. */
(function () {
    'use strict';
    const fp = window.FpContable;
    const raiz = document.getElementById('fpCuentasImportar');
    const C = window.FpCuentas;
    if (!fp || !raiz || !C) return;

    const acciones = ((fp.pagina.funciones || {}).importar_cuentas || {}).acciones || {};
    const limite = (fp.pagina.limites || {}).tabla || {};
    const MAXIMO_DE_FILAS = 300;   // filas que se pintan de una vez; el resto, con «Mostrar todas»
    const $ = function (selector) { return raiz.querySelector(selector); };
    const pasos = {subir: $('[data-fp-paso="subir"]'), columnas: $('[data-fp-paso="columnas"]'),
        revisar: $('[data-fp-paso="revisar"]'), resultado: $('[data-fp-paso="resultado"]')};
    const formSubir = $('[data-fp-subir]'), campoArchivo = formSubir.elements.archivo, elegido = $('[data-fp-elegido]');
    const formMapeo = $('[data-fp-mapeo]'), formConfirmar = $('[data-fp-confirmar]');
    const mensaje = $('[data-fp-importar-mensaje]');
    const claveroDeSubida = fp.clavero(fp.pagina.clave_sugerida), claveroDeConfirmar = fp.clavero();
    const estado = {lote: null, filtro: 'todas', todas: false};
    const TEXTOS = {mapeo_pendiente: 'Has cambiado columnas sin aplicarlas: pulsa «Aplicar las columnas» y revisa la vista '
        + 'previa antes de confirmar.'};

    function avisar(texto, tipo, opciones) {
        return fp.avisar(texto, tipo, Object.assign({caja: mensaje}, opciones || {}));
    }

    function avisarDe(r, opciones) {
        return fp.avisarDe(r, Object.assign({caja: mensaje}, opciones || {}));
    }

    function vaciar(nodo) {
        while (nodo.firstChild) nodo.removeChild(nodo.firstChild);
    }

    function recordarEnLaUrl(lote) {
        try {
            window.history.replaceState(null, '', fp.paginaUrl('cuentas_importar', {}, lote ? {lote: lote.id} : {}));
        } catch (_) { /* sin historial: no pasa nada */ }
    }

    // ---------------------------------------------------------------- pintar el lote

    function tag(texto, estadoVisual) {
        return fp.nodo('span', {class: 'fp-work-tag', 'data-state': estadoVisual || null, text: texto});
    }

    function faltanColumnas(lote) {
        return ((lote.resumen || {}).faltan_columnas || []).length > 0;
    }

    /* Lo elegido en los select de las columnas: {dato: encabezado, o '' sin columna}. */
    function valoresDelMapeo() {
        const valores = {};
        C.CAMPOS_DEL_MAPEO.forEach(function (campo) { valores[campo] = formMapeo.elements[campo].value; });
        return valores;
    }

    function pintarColumnas(lote) {
        $('[data-fp-archivo]').textContent = C.textoDelArchivo(lote);
        Array.prototype.forEach.call(formMapeo.querySelectorAll('[data-fp-columna]'), function (select) {
            vaciar(select);
            select.appendChild(fp.nodo('option', {value: '', text: 'Ninguna'}));
            (lote.encabezados || []).forEach(function (encabezado) {
                select.appendChild(fp.nodo('option', {value: encabezado, text: encabezado}));
            });
            const columna = (lote.columnas || {})[select.name];
            select.value = columna || '';
        });
        const encabezados = $('[data-fp-muestra-encabezados]'), muestra = $('[data-fp-muestra]');
        vaciar(encabezados);
        vaciar(muestra);
        encabezados.appendChild(fp.nodo('tr', {}, (lote.encabezados || []).map(function (e) {
            return fp.nodo('th', {scope: 'col', text: e});
        })));
        (lote.muestra || []).forEach(function (fila) {
            muestra.appendChild(fp.nodo('tr', {}, fila.map(function (valor) { return fp.nodo('td', {text: valor}); })));
        });
    }

    function pintarResumen(lote) {
        const r = lote.resumen || {}, contenedor = $('[data-fp-resumen]');
        const sinColumnas = faltanColumnas(lote);
        vaciar(contenedor);
        // Sin las columnas obligatorias el servidor no revisa ninguna fila: no hay cifras que dar (saldrían todas en 0).
        contenedor.hidden = sinColumnas;
        if (!sinColumnas) {
            [['todas', 'Todas las filas', (lote.filas || []).length], ['error', 'Con error', r.con_error || 0],
                ['duplicada', 'Ya existen', r.duplicadas || 0], ['valida', 'Se crearán', r.validas || 0]].forEach(function (cifra) {
                contenedor.appendChild(fp.nodo('button', {type: 'button', 'data-filtro': cifra[0],
                    'aria-pressed': estado.filtro === cifra[0] ? 'true' : 'false'}, [
                    fp.nodo('span', {text: cifra[1]}), fp.nodo('strong', {text: String(cifra[2])})]));
            });
        }
        const faltan = $('[data-fp-faltan]');
        faltan.hidden = !sinColumnas;
        faltan.textContent = r.texto || '';
    }

    function filaDe(f) {
        const estados = {valida: 'completada', duplicada: 'descartada', error: 'error'};
        const errores = f.errores && f.errores.length
            ? fp.nodo('ul', {class: 'fp-cuentas-observaciones'}, f.errores.map(function (e) { return fp.nodo('li', {text: e}); }))
            : fp.nodo('span', {class: 'text-muted', text: f.estado === 'duplicada' ? 'Su código ya está en el plan.' : '—'});
        const celda = function (etiqueta, hijos) { return fp.nodo('td', {'data-label': etiqueta}, hijos); };
        return fp.nodo('tr', {'data-fila': f.fila, 'data-estado': f.estado}, [
            celda('Fila', [String(f.fila)]),
            celda('Código', [f.codigo ? fp.nodo('code', {text: f.codigo}) : fp.nodo('span', {class: 'text-muted', text: 'sin código'})]),
            celda('Nombre', [f.nombre || '']),
            celda('Padre', [f.padre ? fp.nodo('code', {text: f.padre}) : fp.nodo('span', {class: 'text-muted', text: 'en la raíz'})]),
            celda('Tipo', [f.tipo ? C.TIPOS[f.tipo] || f.tipo : fp.nodo('span', {class: 'text-muted', text: 'sin reconocer'})]),
            celda('Clase', [f.clase ? f.clase.charAt(0).toUpperCase() + f.clase.slice(1) : fp.nodo('span', {class: 'text-muted', text: 'sin clase'})]),
            celda('Estado', [tag(C.ESTADOS_DE_FILA[f.estado] || f.estado, estados[f.estado])]),
            celda('Observaciones', [errores])
        ]);
    }

    function pintarFilas(lote) {
        const cuerpo = $('[data-fp-filas]');
        vaciar(cuerpo);
        const filas = C.filasDe(lote, estado.filtro);
        const pintadas = estado.todas ? filas : filas.slice(0, MAXIMO_DE_FILAS);
        pintadas.forEach(function (f) { cuerpo.appendChild(filaDe(f)); });
        $('[data-fp-tabla]').hidden = !filas.length;
        $('[data-fp-mas]').hidden = pintadas.length >= filas.length;
        // Sin las columnas obligatorias no hay filas revisadas ni estados (lo dice el aviso de las columnas que faltan).
        $('[data-fp-conteo]').textContent = faltanColumnas(lote) ? '' : !filas.length ? 'Ninguna fila con ese estado.'
            : (pintadas.length < filas.length ? 'Se ven ' + pintadas.length + ' de ' + filas.length + ' filas.'
                : 'Se ven ' + C.plural(filas.length, 'fila', 'filas') + '.');
    }

    function pintarConfirmar(lote) {
        const r = lote.resumen || {};
        const decision = C.confirmable(lote);
        const duplicadas = $('[data-fp-duplicadas]');
        const conDuplicadas = (r.duplicadas || 0) > 0;
        duplicadas.hidden = !conDuplicadas;
        $('[data-fp-duplicadas-ayuda]').textContent = conDuplicadas
            ? C.plural(r.duplicadas, 'cuenta del archivo ya existe', 'cuentas del archivo ya existen') + ' en la empresa (por su código). Elige qué hacer con ellas.'
            : '';
        const actualizar = $('[data-fp-actualizar-nombre]');
        actualizar.hidden = !acciones.actualizar_nombre;
        formConfirmar.elements.eleccion_duplicadas.forEach(function (radio) {
            if (radio.value === 'actualizar_nombre') radio.disabled = !acciones.actualizar_nombre;
        });
        // Una columna cambiada en el paso 2 y sin aplicar: la confirmación usaría el mapeo guardado, no el que se ve.
        const pendiente = !!acciones.importar && C.mapeoPendiente(lote, valoresDelMapeo());
        const boton = $('[data-fp-crear]');
        boton.textContent = C.textoDelBoton(lote);
        boton.disabled = !decision.puede || !acciones.importar || pendiente;
        $('[data-fp-confirmar-ayuda]').textContent = pendiente ? TEXTOS.mapeo_pendiente : decision.texto
            || (acciones.importar ? 'Las cuentas se crean todas a la vez o ninguna. Repetir la confirmación no las duplica.' : '');
    }

    function mostrar(nombres) {
        Object.keys(pasos).forEach(function (nombre) { pasos[nombre].hidden = nombres.indexOf(nombre) === -1; });
    }

    function mostrarLote(lote, opciones) {
        const o = opciones || {};
        const otro = !estado.lote || estado.lote.id !== lote.id;
        estado.lote = lote;
        recordarEnLaUrl(lote);
        if (lote.estado === 'confirmado') {
            mostrar(['resultado']);
            $('[data-fp-resultado]').textContent = C.textoDelResultado(lote) + ' Archivo «' + lote.archivo + '», confirmado el '
                + fp.formato.fecha(lote.confirmado_en) + '.';
            $('[data-fp-ir-al-plan]').setAttribute('href', fp.paginaUrl('cuentas'));
            if (!o.sinFoco) $('#fpImportarResultadoTitulo').focus();
            return;
        }
        if (otro || o.filtroInicial) {
            estado.filtro = C.filtroInicial(lote);
            estado.todas = false;
            fp.quitarErrores(formConfirmar);
            formConfirmar.reset();
            claveroDeConfirmar.renovar();
        }
        mostrar(acciones.importar ? ['subir', 'columnas', 'revisar'] : ['columnas', 'revisar']);
        pintarColumnas(lote);
        pintarResumen(lote);
        pintarFilas(lote);
        pintarConfirmar(lote);
    }

    function olvidarLote() {
        estado.lote = null;
        recordarEnLaUrl(null);
        mostrar(['subir']);
    }

    async function releerLote() {
        if (!estado.lote) return;
        const r = await fp.leer(C.ruta('lote', estado.lote.id));
        if (r.ok) mostrarLote(r.datos.lote, {sinFoco: true});
        else if (r.tipo === 'no_existe') olvidarLote();
    }

    // ---------------------------------------------------------------- 1. subir

    campoArchivo.addEventListener('change', function () {
        const archivo = campoArchivo.files && campoArchivo.files[0];
        claveroDeSubida.renovar();   // otro archivo, otra clave
        fp.quitarErrores(formSubir);
        elegido.textContent = archivo ? 'Elegido: «' + archivo.name + '» (' + C.tamano(archivo.size) + ').' : 'Ningún archivo elegido.';
        const problema = C.revisarArchivo(archivo, limite);
        if (problema) fp.pintarErrores(formSubir, {archivo: [problema]});
    });

    formSubir.addEventListener('submit', function (evento) {
        evento.preventDefault();
        const archivo = (campoArchivo.files && campoArchivo.files[0]) || null;
        const problema = C.revisarArchivo(archivo, limite);
        if (problema) {
            fp.pintarErrores(formSubir, {archivo: [problema]});
            avisar(problema, 'error');
            return;
        }
        fp.ocupado(formSubir, async function () {
            fp.quitarErrores(formSubir);
            avisar('');
            const r = await fp.subir(C.ruta('importar'), {archivo: archivo}, {clavero: claveroDeSubida});
            if (r.ok) {
                mostrarLote(r.datos.lote);
                const resumen = r.datos.lote.resumen || {};
                avisar(r.datos.repetido ? 'Ese archivo ya estaba subido con este mismo envío: se muestra su vista previa.'
                    : 'Archivo leído: revisa las columnas y las filas antes de confirmar.' + (resumen.con_error
                        ? ' ' + C.plural(resumen.con_error, 'fila tiene', 'filas tienen') + ' errores.' : ''),
                    resumen.con_error ? 'aviso' : 'exito');
                return;
            }
            // El archivo no se aceptó: su error junto al campo; lo elegido y lo que ya se veía siguen como estaban.
            const delArchivo = C.erroresDelArchivo(r);
            if (delArchivo) {
                const sueltos = fp.pintarErrores(formSubir, delArchivo);
                avisar(r.tipo === 'grande' ? r.texto : 'No se pudo usar el archivo: ' + (delArchivo.archivo || []).join(' '), 'error',
                    {detalle: sueltos});
                return;
            }
            if (r.codigo === 'clave_usada') claveroDeSubida.renovar();
            avisarDe(r);
        });
    });

    // ---------------------------------------------------------------- 2. columnas

    formMapeo.addEventListener('submit', function (evento) {
        evento.preventDefault();
        const lote = estado.lote;
        if (!lote) return;
        const valores = valoresDelMapeo();
        fp.ocupado(formMapeo, async function () {
            fp.quitarErrores(formMapeo);
            avisar('');
            const r = await fp.enviar(C.ruta('mapeo', lote.id), C.cuerpoDelMapeo(valores));
            if (r.ok) {
                mostrarLote(r.datos.lote, {filtroInicial: true});
                avisar('Columnas aplicadas: la vista previa se volvió a calcular.', 'exito');
                return;
            }
            if (r.tipo === 'validacion') {
                avisar(r.texto, 'error', {detalle: fp.pintarErrores(formMapeo, r.errores)});
                return;
            }
            if (r.tipo === 'conflicto' && r.datos && r.datos.lote) {
                mostrarLote(r.datos.lote);
                avisar(r.texto, 'aviso');
                return;
            }
            if (r.tipo === 'no_existe') olvidarLote();
            avisarDe(r);
        });
    });
    // Elegir otra columna sin aplicarla deja «Crear las cuentas» sin poder pulsarse, con el motivo; volver a la columna
    // guardada lo deja como estaba.
    formMapeo.addEventListener('change', function () {
        if (estado.lote && estado.lote.estado === 'vista_previa') pintarConfirmar(estado.lote);
    });

    // ---------------------------------------------------------------- 3. revisar y confirmar

    $('[data-fp-resumen]').addEventListener('click', function (evento) {
        const boton = evento.target.closest('[data-filtro]');
        if (!boton || !estado.lote) return;
        estado.filtro = boton.getAttribute('data-filtro');
        estado.todas = false;
        pintarResumen(estado.lote);
        pintarFilas(estado.lote);
        const actual = $('[data-filtro="' + estado.filtro + '"]');
        if (actual) actual.focus();
    });
    $('[data-accion="todas"]').addEventListener('click', function () {
        estado.todas = true;
        if (estado.lote) pintarFilas(estado.lote);
    });

    formConfirmar.addEventListener('submit', function (evento) {
        evento.preventDefault();
        const lote = estado.lote;
        if (!lote) return;
        // La misma comprobación al enviar (con Intro, o si el botón siguiera activo): con columnas sin aplicar no se confirma.
        if (C.mapeoPendiente(lote, valoresDelMapeo())) {
            pintarConfirmar(lote);
            avisar(TEXTOS.mapeo_pendiente, 'aviso');
            return;
        }
        const elegida = Array.prototype.find.call(formConfirmar.elements.eleccion_duplicadas, function (r) { return r.checked; });
        // Sin cuentas repetidas no hay nada que elegir: se omiten (no hay ninguna). Con ellas, lo elige la persona.
        const duplicadas = elegida ? elegida.value : ((lote.resumen || {}).duplicadas ? null : 'omitir');
        fp.ocupado(formConfirmar, async function () {
            fp.quitarErrores(formConfirmar);
            avisar('');
            const r = await fp.enviar(C.ruta('confirmar', lote.id), {duplicadas: duplicadas}, {clavero: claveroDeConfirmar});
            if (r.ok) {
                mostrarLote(r.datos.lote);
                avisar(r.datos.repetido ? 'Esta importación ya estaba confirmada con este mismo envío: no se duplicó nada.'
                    : C.textoDelResultado(r.datos.lote), 'exito');
                return;
            }
            if (r.tipo === 'validacion') {
                const sueltos = fp.pintarErrores(formConfirmar, r.errores);
                avisar(r.texto, 'error', {detalle: sueltos});
                if (r.codigo === 'filas_con_error' || r.codigo === 'faltan_columnas') await releerLote();
                return;
            }
            if (r.tipo === 'conflicto' && r.datos && r.datos.lote) {
                mostrarLote(r.datos.lote, {sinFoco: true});
                avisar(r.texto, 'aviso');
                return;
            }
            if (r.tipo === 'conflicto' && r.codigo === 'plan_cambiado') {
                await releerLote();   // la vista previa de ahora; repetir es seguro
                avisar(r.texto, 'error');
                return;
            }
            if (r.tipo === 'no_existe') olvidarLote();
            avisarDe(r);
        }).finally(function () {
            // Al terminar, `ocupado` vuelve a activar los botones que desactivó, también «Crear las cuentas» aunque el lote
            // que se acaba de releer ya no se pueda confirmar (filas con error, columnas que faltan): se pinta como quedó.
            // Con otro envío todavía en curso (este no salió: `ocupado` estaba ocupado), se deja para cuando acabe aquel.
            if (formConfirmar.getAttribute('aria-busy') === 'true') return;
            if (estado.lote && estado.lote.estado === 'vista_previa') pintarConfirmar(estado.lote);
        });
    });

    Array.prototype.forEach.call(raiz.querySelectorAll('[data-accion="otro"]'), function (boton) {
        boton.addEventListener('click', function () {
            formSubir.reset();
            fp.quitarErrores(formSubir);
            claveroDeSubida.renovar();
            elegido.textContent = 'Ningún archivo elegido.';
            avisar('');
            olvidarLote();
            campoArchivo.focus();
        });
    });

    // ---------------------------------------------------------------- arranque

    (async function () {
        $('[data-fp-limite]').textContent = limite.texto ? 'Admite ' + limite.texto : '';
        if (!acciones.importar) {
            // Solo consulta (plan vencido): la base ya lo dice arriba. Un lote se puede ver, pero no se sube otro
            // archivo, no se cambian sus columnas ni se confirma (el servidor respondería 403 `plan`).
            formSubir.hidden = true;
            pasos.subir.appendChild(fp.nodo('p', {class: 'fp-work-empty', text: 'Ahora no se pueden importar cuentas.'}));
            formMapeo.querySelector('button[type="submit"]').hidden = true;
            Array.prototype.forEach.call(formMapeo.querySelectorAll('[data-fp-columna]'), function (select) { select.disabled = true; });
            Array.prototype.forEach.call(raiz.querySelectorAll('[data-accion="otro"]'), function (boton) { boton.hidden = true; });
        }
        let pedido = null;
        try {
            pedido = Number(new URLSearchParams(window.location.search).get('lote')) || null;
        } catch (_) { pedido = null; }
        if (!pedido) return;
        const r = await fp.leer(C.ruta('lote', pedido));
        if (r.ok) {
            mostrarLote(r.datos.lote, {sinFoco: true});
            return;
        }
        if (r.tipo === 'no_existe') recordarEnLaUrl(null);
        avisarDe(r);
    }());
}());
