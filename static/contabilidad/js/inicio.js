/* «Inicio contable» (recorrido contable, paquete U3). Pantalla funcional: el diseño lo hace Codex después.
   API que consume (bajo /contabilidad/api/): GET inicio/.
   Todo lo común sale de window.FpContable (static/contabilidad/js/api.js): empresa en la consulta y en el cuerpo, CSRF,
   archivos, respuestas que no son JSON, 409, errores por campo, claves de envío y formato de importes y fechas. Aquí no se
   llama a fetch ni se vuelve a escribir nada de eso. La lógica sin DOM (los pasos, los avisos, los textos de cada etapa)
   está en libro_comun.js (window.FpLibro). */
(function () {
    'use strict';
    const fp = window.FpContable;
    const L = window.FpLibro;
    const raiz = document.getElementById('fpInicio');
    if (!fp || !L || !raiz) return;
    const n = fp.nodo;
    const $ = function (selector) { return raiz.querySelector(selector); };
    const ESTADO_DEL_PASO = {hecho: 'completada', siguiente: 'revisar', pendiente: 'pendiente', no_disponible: 'descartada'};

    function vaciar(nodo) {
        while (nodo.firstChild) nodo.removeChild(nodo.firstChild);
        return nodo;
    }

    function href(e) {
        return fp.paginaUrl(e.codigo, null, e.consulta);
    }

    function etapa(titulo, valor, detalle, codigo) {
        return n('div', {'data-etapa': codigo}, [n('span', {text: titulo}), n('strong', {class: 'h5', text: valor}),
            detalle ? n('small', {text: detalle}) : null]);
    }

    function pintarEtapas(datos) {
        const etapas = datos.etapas || {};
        const plan = etapas.plan_cuentas || {}, apertura = etapas.apertura || {}, conciliacion = etapas.conciliacion || {};
        $('[data-fp-empresa]').textContent = datos.empresa ? 'Empresa: ' + datos.empresa.nombre : '';
        const detallePlan = plan.estado === 'no_disponible' ? plan.causa
            : plan.cuentas === null || plan.cuentas === undefined ? 'Todavía no tiene cuentas.'
                : L.plural(plan.cuentas, 'cuenta', 'cuentas') + (plan.importado_en ? ' · importado el ' + fp.formato.fecha(plan.importado_en) : '');
        const detalleApertura = apertura.estado === 'no_disponible' ? apertura.causa
            : apertura.fecha ? 'Fecha de corte: ' + fp.formato.fecha(apertura.fecha) : 'Sin fecha de corte.';
        vaciar($('[data-fp-etapas]')).append(
            etapa('Plan de cuentas', L.textoDeLaEtapa('plan_cuentas', plan), detallePlan, 'plan_cuentas'),
            etapa('Apertura contable', L.textoDeLaEtapa('apertura', apertura), detalleApertura, 'apertura'),
            etapa('Conciliación bancaria', L.textoDeLaEtapa('conciliacion', conciliacion),
                conciliacion.estado === 'no_disponible' ? conciliacion.causa : '', 'conciliacion'));
        $('[data-fp-estado]').hidden = false;
    }

    function pintarPasos(datos) {
        const lista = vaciar($('[data-fp-lista-pasos]'));
        L.pasos(datos).forEach(function (paso) {
            const enlaces = paso.enlaces.map(function (e, i) {
                return n('a', {href: href(e), class: 'btn btn-sm ' + (paso.estado === 'siguiente' && i === 0 ? 'btn-primary' : 'btn-outline-secondary'),
                    text: e.texto});
            });
            lista.appendChild(n('li', {'data-paso': paso.codigo, 'data-estado': paso.estado,
                'aria-current': paso.estado === 'siguiente' ? 'step' : null}, [
                n('div', {class: 'fp-inicio-paso-cabecera'}, [
                    n('h3', {class: 'mb-0', text: paso.titulo}),
                    n('span', {class: 'fp-work-tag', 'data-state': ESTADO_DEL_PASO[paso.estado], text: L.ESTADOS_DEL_PASO[paso.estado]})]),
                paso.texto ? n('p', {class: 'mb-0 mt-1', text: paso.texto}) : null,
                enlaces.length ? n('div', {class: 'fp-work-actions mb-0'}, enlaces) : null]));
        });
        $('[data-fp-pasos]').hidden = false;
    }

    function pintarAvisos(datos) {
        const lista = vaciar($('[data-fp-lista-avisos]'));
        const avisos = L.avisos(datos.acceso);
        avisos.forEach(function (a) {
            lista.appendChild(n('li', {'data-aviso': a.codigo}, [n('span', {text: a.texto}),
                a.url ? n('a', {href: a.url, text: 'Ir a resolverlo'}) : null]));
        });
        $('[data-fp-avisos]').hidden = !avisos.length;
    }

    function pintarPendientes(datos) {
        const lista = vaciar($('[data-fp-lista-pendientes]'));
        (datos.pendientes || []).forEach(function (p) {
            lista.appendChild(n('li', {'data-pendiente': p.codigo, 'data-origen': p.origen}, [
                p.url ? n('a', {href: p.url, text: p.titulo}) : n('span', {text: p.titulo}),
                n('small', {text: L.plural(p.cantidad, 'pendiente', 'pendientes')})]));
        });
        const sin = L.origenesSinPendientes(datos);
        const nota = $('[data-fp-sin-pendientes]');
        nota.textContent = sin.length ? 'Sin pendientes en: ' + sin.join(', ') + '.' : '';
        nota.hidden = !sin.length;
        $('[data-fp-pendientes]').hidden = !(datos.pendientes || []).length && !sin.length;
    }

    async function cargar() {
        const r = await fp.leer(L.ruta('inicio'));
        $('[data-fp-cargando]').hidden = true;
        if (!r.ok) {
            fp.avisarDe(r);
            return;
        }
        pintarEtapas(r.datos);
        pintarPasos(r.datos);
        pintarAvisos(r.datos);
        pintarPendientes(r.datos);
    }

    cargar();
}());
