/* «Asientos manuales» (recorrido contable, paquete U5). Pantalla funcional: el diseño lo hace Codex después.
   API que consume (bajo /contabilidad/api/): GET asientos/?mes=&estado=&origen_tipo=&sin_respaldo=&pagina=. Cada expediente
   se abre en «Nuevo asiento» (asiento_nuevo.js, ?expediente=<id>), que lo edita, lo confirma, lo descarta o lo reversa.
   Todo lo común sale de window.FpContable (static/contabilidad/js/api.js): empresa en la consulta y en el cuerpo, CSRF,
   archivos, respuestas que no son JSON, 409, errores por campo, claves de envío y formato de importes y fechas. Aquí no se
   llama a fetch ni se vuelve a escribir nada de eso. La lógica sin DOM (la consulta, la marca «Sin respaldo», los
   estados) está en asientos_comun.js (window.FpAsientos). */
(function () {
    'use strict';
    const fp = window.FpContable;
    const A = window.FpAsientos;
    const raiz = document.getElementById('fpAsientos');
    if (!fp || !A || !raiz) return;
    const n = fp.nodo, f = fp.formato;
    const $ = function (selector) { return raiz.querySelector(selector); };
    const filtros = $('[data-fp-filtros]');
    const funciones = (fp.pagina && fp.pagina.funciones) || {};
    const alEntrar = A.consultaDesde(window.location.search);
    const extra = {codigo: alEntrar.codigo};
    let ultima = null, aplicados = null;

    function vaciar(nodo) {
        while (nodo.firstChild) nodo.removeChild(nodo.firstChild);
        return nodo;
    }

    function valores() {
        return {mes: filtros.mes.value, todos: filtros.todos.checked, estado: filtros.estado.value,
            origen_tipo: filtros.origen_tipo.value, sin_respaldo: filtros.sin_respaldo.value};
    }

    function poner(v) {
        filtros.todos.checked = v.mes === A.TODOS;
        filtros.mes.value = v.mes && v.mes !== A.TODOS ? v.mes : '';
        filtros.mes.disabled = filtros.todos.checked;
        ['estado', 'origen_tipo', 'sin_respaldo'].forEach(function (c) { filtros[c].value = v[c] || ''; });
    }

    // ---------------------------------------------------------------- la respuesta

    function etiqueta(texto, estado, extraAtributos) {
        return n('span', Object.assign({class: 'fp-work-tag', 'data-state': estado || null, text: texto}, extraAtributos || {}));
    }

    function filaDe(e) {
        const enlace = A.enlaceDe(e);
        const bloquea = (e.excepciones || []).some(function (x) { return x.nivel === 'bloquea'; });
        return n('tr', {'data-expediente': String(e.id), 'data-estado': e.estado, 'data-origen': e.origen}, [
            n('td', {'data-label': 'Fecha', class: 'fp-asientos-fecha', text: f.fecha(e.fecha, '—')}),
            n('td', {'data-label': 'Asiento'}, [n('strong', {text: A.conceptoDe(e)}), n('small', {text: A.origenDe(e)}),
                e.motivo ? n('small', {text: 'Motivo: ' + e.motivo}) : null]),
            n('td', {'data-label': 'Importe', class: 'text-right fp-work-money', text: f.importe(e.importe)}),
            n('td', {'data-label': 'Estado', class: 'fp-asientos-estado'}, [
                etiqueta(A.estadoDe(e), A.marcaDe(e), {'data-estado': e.estado}),
                A.sinRespaldo(e) ? etiqueta('Sin respaldo', 'pendiente', {'data-fp-sin-respaldo': true}) : null,
                bloquea && e.estado === 'borrador' ? etiqueta('No cuadra', 'pendiente', {'data-fp-no-cuadra': true}) : null]),
            n('td', {'data-label': 'En el libro'}, [
                e.asiento ? n('a', {href: fp.paginaUrl('asiento', {id: e.asiento.id}), text: 'N.º ' + e.asiento.numero}) : '—',
                e.reverso ? n('small', {}, ['Reversado por ', n('a', {href: fp.paginaUrl('asiento', {id: e.reverso.id}),
                    text: 'N.º ' + e.reverso.numero})]) : null]),
            n('td', {'data-label': 'Abrir'}, enlace ? [n('a', {class: 'btn btn-outline-secondary btn-sm', 'data-fp-abrir': true,
                href: fp.paginaUrl(enlace.codigo, enlace.parametros, enlace.consulta), text: enlace.texto})] : [])]);
    }

    function pintarPendientes(datos) {
        const caja = vaciar($('[data-fp-pendientes]'));
        const otros = A.pendientesDeOtrosMeses(datos.resumen, datos.mes);
        if (!otros.length) {
            caja.hidden = true;
            return;
        }
        caja.appendChild(n('strong', {text: datos.mes === A.TODOS ? 'Borradores sin confirmar: ' : 'Borradores sin confirmar de otros meses: '}));
        caja.appendChild(n('ul', {class: 'mb-0 mt-2'}, otros.map(function (p) {
            return n('li', {'data-mes': p.mes}, [n('a', {href: fp.paginaUrl('asientos', null, {mes: p.mes, estado: 'borrador'}), text: p.texto})]);
        })));
        caja.hidden = false;
    }

    function pintarContadores(datos) {
        const caja = vaciar($('[data-fp-contadores]'));
        A.contadores(datos.resumen).forEach(function (c) {
            caja.appendChild(n('div', {'data-contador': c.estado}, [n('strong', {text: String(c.cantidad)}), n('span', {text: c.texto})]));
        });
        const sin = datos.resumen && datos.resumen.sin_respaldo;
        if (sin) {
            caja.appendChild(n('button', {type: 'button', 'data-contador': 'sin_respaldo', 'aria-pressed': String(filtros.sin_respaldo.value === '1'),
                onclick: function () { filtros.sin_respaldo.value = '1'; consultar(1, true); }},
            [n('strong', {text: String(sin)}), n('span', {text: 'Sin respaldo (ver solo estos)'})]));
        }
        caja.hidden = !caja.firstChild;
    }

    function pintar(datos) {
        ultima = datos;
        pintarPendientes(datos);
        pintarContadores(datos);
        const p = A.paginas(datos.paginacion);
        $('[data-fp-resumen]').textContent = (datos.mes === A.TODOS ? 'Todos los meses' : 'Mes de ' + A.mes(datos.mes)) + ': '
            + A.plural(datos.paginacion.total, 'expediente', 'expedientes') + ' con estos filtros.';
        $('[data-fp-leyenda]').textContent = 'Asientos manuales ' + (datos.mes === A.TODOS ? 'de todos los meses' : 'de ' + A.mes(datos.mes));
        const cuerpo = vaciar($('[data-fp-filas]'));
        datos.asientos.forEach(function (e) { cuerpo.appendChild(filaDe(e)); });
        $('[data-fp-tabla]').hidden = !datos.asientos.length;
        const vacio = vaciar($('[data-fp-vacio]'));
        if (!datos.asientos.length) {
            vacio.appendChild(n('p', {class: 'mb-0', text: datos.paginacion.total ? 'Esta página ya no tiene asientos.'
                : 'No hay asientos ' + (datos.mes === A.TODOS ? '' : 'de ' + A.mes(datos.mes) + ' ') + 'con estos filtros.'}));
            if (datos.paginacion.total) {
                vacio.appendChild(n('button', {type: 'button', class: 'btn btn-outline-secondary btn-sm mt-2', 'data-fp-primera': true,
                    text: 'Ir a la primera página', onclick: function () { aLaPagina(1); }}));
            }
        }
        vacio.hidden = !!datos.asientos.length;
        const nav = $('[data-fp-paginacion]');
        nav.hidden = p.paginas <= 1;
        $('[data-fp-pagina]').textContent = p.texto;
        $('[data-fp-anterior]').disabled = !p.anterior;
        $('[data-fp-siguiente]').disabled = !p.siguiente;
    }

    async function consultar(pagina, enfocar) {
        const consulta = A.consultaDeLaBandeja(valores(), extra, pagina);
        $('[data-fp-cargando]').hidden = false;
        const r = await fp.ocupado(filtros, function () { return fp.leer(A.ruta('asientos'), consulta); });
        $('[data-fp-cargando]').hidden = true;
        if (r === null) return;
        if (!r.ok) {
            const sueltos = r.tipo === 'validacion' ? fp.pintarErrores(filtros, r.errores) : [];
            fp.avisarDe(r, {detalle: sueltos});
            return;
        }
        fp.quitarErrores(filtros);
        fp.avisar('');
        aplicados = Object.assign({}, consulta, {mes: r.datos.mes});
        poner(aplicados);
        const enLaUrl = Object.assign({}, aplicados);
        delete enLaUrl.por_pagina;
        try {
            window.history.replaceState(null, '', window.location.pathname + A.busquedaDe(enLaUrl));
        } catch (_) { /* sin historial (vista previa): no importa */ }
        pintar(r.datos);
        if (enfocar) $('#fpAsientosListaTitulo').focus();
    }

    function aLaPagina(numero) {
        if (aplicados) poner(aplicados);
        consultar(numero, true);
    }

    // ---------------------------------------------------------------- eventos y arranque

    filtros.addEventListener('submit', function (evento) {
        evento.preventDefault();
        consultar(1, true);
    });
    filtros.todos.addEventListener('change', function () { filtros.mes.disabled = filtros.todos.checked; });
    $('[data-fp-mes-actual]').addEventListener('click', function () {
        filtros.todos.checked = false;
        filtros.mes.disabled = false;
        filtros.mes.value = '';
        consultar(1, true);
    });
    $('[data-fp-anterior]').addEventListener('click', function () {
        const p = A.paginas(ultima && ultima.paginacion);
        if (p.anterior) aLaPagina(p.anterior);
    });
    $('[data-fp-siguiente]').addEventListener('click', function () {
        const p = A.paginas(ultima && ultima.paginacion);
        if (p.siguiente) aLaPagina(p.siguiente);
    });

    if (A.acciones(funciones).registrar) {
        $('[data-fp-nuevo]').appendChild(n('a', {class: 'btn btn-primary', href: fp.paginaUrl('asiento_nuevo'),
            text: 'Registrar un asiento manual'}));
        $('[data-fp-nuevo]').hidden = false;
    }
    poner(alEntrar);
    consultar(Number(alEntrar.pagina) || 1, false);
}());
