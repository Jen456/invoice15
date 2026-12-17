/* «Libro mayor» (recorrido contable, paquete U5). Pantalla funcional: el diseño lo hace Codex después.
   API que consume (bajo /contabilidad/api/): GET mayor/?cuenta=&desde=&hasta=&tercero_tipo=&tercero_identificacion= ·
   GET cuentas/ (el selector de cuenta).
   Todo lo común sale de window.FpContable (static/contabilidad/js/api.js): empresa en la consulta y en el cuerpo, CSRF,
   archivos, respuestas que no son JSON, 409, errores por campo, claves de envío y formato de importes y fechas. Aquí no se
   llama a fetch ni se vuelve a escribir nada de eso. La lógica sin DOM (la consulta, el saldo inicial de la apertura, las
   causas) está en mayor_comun.js (window.FpMayor). */
(function () {
    'use strict';
    const fp = window.FpContable;
    const M = window.FpMayor;
    const raiz = document.getElementById('fpMayor');
    if (!fp || !M || !raiz) return;
    const n = fp.nodo, f = fp.formato;
    const $ = function (selector) { return raiz.querySelector(selector); };
    const filtros = $('[data-fp-filtros]');
    // Lo que la URL trae (los enlaces del diario, de la ficha del asiento, del asistente y del balance).
    const alEntrar = M.consultaDesde(window.location.search, M.FILTROS_MAYOR);
    const extra = {tercero_id: alEntrar.tercero_id};
    let ultima = null;   // la última respuesta buena
    let aplicada = null;   // su consulta: la que repite la paginación

    function vaciar(nodo) {
        while (nodo.firstChild) nodo.removeChild(nodo.firstChild);
        return nodo;
    }

    function valores() {
        return {cuenta: filtros.cuenta.value, desde: filtros.desde.value, hasta: filtros.hasta.value,
            tercero_tipo: filtros.tercero_tipo.value, tercero_identificacion: filtros.tercero_identificacion.value};
    }

    function conLado(valor) {
        return M.conLado(valor, f);
    }

    // ---------------------------------------------------------------- selector de cuentas

    async function cargarCuentas(elegida) {
        const campo = filtros.cuenta;
        const r = await fp.leer(M.ruta('cuentas'));
        if (!r.ok) {
            // Sin permiso de ver el plan (o cualquier otro rechazo): el selector queda solo con la cuenta de la URL.
            if (elegida) campo.appendChild(n('option', {value: elegida, text: 'Cuenta n.º ' + elegida}));
            else $('[data-fp-elegir]').textContent = 'No puedes ver el plan de cuentas: abre el mayor de una cuenta desde el diario o el balance.';
            campo.value = elegida || '';
            return;
        }
        (r.datos.cuentas || []).filter(function (c) { return c.tipo === 'movimiento'; }).forEach(function (c) {
            campo.appendChild(n('option', {value: String(c.id), text: c.codigo + ' · ' + c.nombre + (c.activa ? '' : ' (desactivada)')}));
        });
        // Una cuenta de la URL que no está en la lista (de grupo, de otra empresa): se pide igual y el servidor responde.
        if (elegida && !Array.prototype.some.call(campo.options, function (o) { return o.value === elegida; })) {
            campo.appendChild(n('option', {value: elegida, text: 'Cuenta n.º ' + elegida}));
        }
        campo.value = elegida || '';
    }

    // ---------------------------------------------------------------- la respuesta

    function celdaDeImporte(etiqueta, valor) {
        return n('td', {'data-label': etiqueta, class: 'text-right fp-work-money', text: M.esCero(valor) ? '' : f.importe(valor)});
    }

    function filaDeSaldo(clase, texto, saldo) {
        return n('tr', {class: 'fp-mayor-' + clase, 'data-fila': clase}, [
            n('td', {'data-label': 'Saldo', colspan: '6'}, [n('strong', {text: texto})]),
            n('td', {'data-label': texto, class: 'text-right fp-work-money', title: M.lado(saldo) || null, text: f.importe(saldo)})]);
    }

    function filaDeMovimiento(m) {
        const marca = M.marcaDelAsiento(m);
        const tercero = M.tercero(m), documento = M.documento(m);
        return n('tr', {'data-asiento': String(m.asiento.id), 'data-linea': String(m.linea), 'data-estado': m.asiento.estado}, [
            n('td', {'data-label': 'Fecha', class: 'fp-mayor-fecha', text: f.fecha(m.fecha)}),
            n('td', {'data-label': 'Asiento'}, [
                n('a', {href: fp.paginaUrl('asiento', {id: m.asiento.id}), text: 'N.º ' + m.asiento.numero}),
                n('small', {text: M.textoDelAsiento(m)}),
                marca ? n('span', {class: 'fp-work-tag', 'data-state': 'descartada', 'data-marca': marca.estado, text: marca.texto}) : null]),
            n('td', {'data-label': 'Concepto', text: m.concepto || '—'}),
            n('td', {'data-label': 'Tercero y documento'}, [tercero || documento ? n('span', {text: tercero}) : '—',
                documento ? n('small', {text: documento}) : null]),
            celdaDeImporte('Debe', m.debe),
            celdaDeImporte('Haber', m.haber),
            n('td', {'data-label': 'Saldo', class: 'text-right fp-work-money', title: M.lado(m.saldo) || null, text: f.importe(m.saldo)})]);
    }

    function pintarProvisional(datos) {
        const caja = vaciar($('[data-fp-provisional]'));
        if (!datos.provisional) {
            caja.hidden = true;
            return;
        }
        caja.appendChild(n('strong', {text: 'Provisional. '}));
        caja.appendChild(n('span', {text: 'Este rango del libro todavía no está completo:'}));
        const destinos = {apertura: 'Ir a la apertura', asientos: 'Ver los borradores', cartera: 'Ir a la cartera inicial'};
        caja.appendChild(n('ul', {class: 'mb-0 mt-2'}, M.causas(datos).map(function (c) {
            return n('li', {'data-causa': c.codigo}, [c.texto, c.pagina ? ' ' : null,
                c.pagina ? n('a', {href: fp.paginaUrl(c.pagina), text: destinos[c.pagina]}) : null]);
        })));
        caja.hidden = false;
    }

    function pintarApertura(datos) {
        const caja = $('[data-fp-apertura]');
        const frase = M.fraseDeLaApertura(datos, f);
        caja.textContent = frase ? frase.texto : '';
        caja.hidden = !frase;
        if (frase) caja.setAttribute('data-codigo', frase.codigo);
        const avisos = vaciar($('[data-fp-avisos]'));
        M.avisos(datos).forEach(function (a) {
            avisos.appendChild(n('p', {class: 'mb-0', 'data-aviso': a.codigo}, [a.texto,
                a.codigo === 'tercero_sin_apertura' ? ' ' : null,
                a.codigo === 'tercero_sin_apertura' ? n('a', {href: fp.paginaUrl('cartera'), text: 'Ver la cartera inicial'}) : null]));
        });
        avisos.hidden = !avisos.firstChild;
    }

    function pintarEnlaces(datos) {
        const nav = vaciar($('[data-fp-enlaces]'));
        nav.appendChild(n('a', {class: 'btn btn-outline-secondary btn-sm', 'data-enlace': 'diario',
            href: fp.paginaUrl('diario', null, {cuenta: datos.cuenta.id, desde: datos.desde, hasta: datos.hasta}),
            text: 'Libro diario de esta cuenta'}));
        nav.appendChild(n('a', {class: 'btn btn-outline-secondary btn-sm', 'data-enlace': 'balance',
            href: fp.paginaUrl('balance', null, {desde: datos.desde, hasta: datos.hasta}), text: 'Balance de comprobación del rango'}));
        nav.hidden = false;
    }

    function pintar(datos) {
        ultima = datos;
        pintarProvisional(datos);
        pintarApertura(datos);
        pintarEnlaces(datos);
        const cuenta = datos.cuenta;
        const tercero = M.textoDelTercero(datos.tercero);
        $('[data-fp-titulo]').textContent = 'Mayor de ' + cuenta.codigo + ' · ' + cuenta.nombre + (cuenta.activa ? '' : ' (desactivada)');
        $('[data-fp-resumen]').textContent = 'Del ' + f.fecha(datos.desde) + ' al ' + f.fecha(datos.hasta)
            + (tercero ? ', solo ' + tercero : '') + ': ' + M.plural(datos.paginacion.total, 'movimiento', 'movimientos') + '.';
        $('[data-fp-leyenda]').textContent = 'Movimientos de ' + cuenta.codigo + ' · ' + cuenta.nombre;
        const p = M.paginas(datos.paginacion);
        const cuerpo = vaciar($('[data-fp-movimientos]'));
        const entrada = M.saldoDeEntrada(datos);
        if (entrada !== null && (p.pagina === 1 || datos.movimientos.length)) {
            cuerpo.appendChild(filaDeSaldo('anterior', p.pagina === 1 ? 'Saldo anterior al ' + f.fecha(datos.desde)
                : 'Viene de la página anterior', entrada));
        }
        datos.movimientos.forEach(function (m) { cuerpo.appendChild(filaDeMovimiento(m)); });
        if (p.pagina >= p.paginas) cuerpo.appendChild(filaDeSaldo('final', 'Saldo final al ' + f.fecha(datos.hasta), datos.saldo_final));
        $('[data-fp-tabla]').hidden = false;
        const totales = vaciar($('[data-fp-totales]'));
        totales.append(
            n('dt', {text: 'Saldo anterior'}), n('dd', {class: 'fp-work-money', 'data-total': 'saldo_anterior', text: conLado(datos.saldo_anterior)}),
            n('dt', {text: 'Debe del rango'}), n('dd', {class: 'fp-work-money', 'data-total': 'debe', text: f.importe(datos.totales.debe)}),
            n('dt', {text: 'Haber del rango'}), n('dd', {class: 'fp-work-money', 'data-total': 'haber', text: f.importe(datos.totales.haber)}),
            n('dt', {text: 'Saldo final'}), n('dd', {class: 'fp-work-money', 'data-total': 'saldo_final', text: conLado(datos.saldo_final)}));
        totales.hidden = false;
        const vacio = vaciar($('[data-fp-vacio]'));
        if (!datos.movimientos.length) {
            vacio.appendChild(n('p', {class: 'mb-0', text: datos.paginacion.total ? 'Esta página ya no tiene movimientos.'
                : 'La cuenta no tiene movimientos del ' + f.fecha(datos.desde) + ' al ' + f.fecha(datos.hasta) + (tercero ? ' de ese tercero' : '') + '.'}));
            if (datos.paginacion.total) {
                vacio.appendChild(n('button', {type: 'button', class: 'btn btn-outline-secondary btn-sm mt-2', 'data-fp-primera': true,
                    text: 'Ir a la primera página', onclick: function () { aLaPagina(1); }}));
            }
        }
        vacio.hidden = !!datos.movimientos.length;
        const nav = $('[data-fp-paginacion]');
        nav.hidden = p.paginas <= 1;
        $('[data-fp-pagina]').textContent = p.texto;
        $('[data-fp-anterior]').disabled = !p.anterior;
        $('[data-fp-siguiente]').disabled = !p.siguiente;
    }

    function limpiar() {
        ultima = null;
        ['[data-fp-tabla]', '[data-fp-totales]', '[data-fp-paginacion]', '[data-fp-vacio]', '[data-fp-apertura]',
            '[data-fp-avisos]', '[data-fp-provisional]', '[data-fp-enlaces]'].forEach(function (s) { $(s).hidden = true; });
        $('[data-fp-resumen]').textContent = '';
        $('[data-fp-titulo]').textContent = 'Movimientos';
    }

    async function consultar(pagina, enfocar) {
        const consulta = M.consultaDelMayor(valores(), extra, pagina);
        if (!consulta.cuenta) {
            // Sin cuenta la API responde 400 en `cuenta`: no se pide, se dice qué falta junto al selector.
            limpiar();
            fp.pintarErrores(filtros, {cuenta: ['Elige la cuenta del mayor.']});
            $('[data-fp-elegir]').hidden = false;
            return;
        }
        $('[data-fp-elegir]').hidden = true;
        $('[data-fp-cargando]').hidden = false;
        const r = await fp.ocupado(filtros, function () { return fp.leer(M.ruta('mayor'), consulta); });
        $('[data-fp-cargando]').hidden = true;
        if (r === null) return;   // ya había una consulta en marcha
        if (!r.ok) {
            const sueltos = r.tipo === 'validacion' ? fp.pintarErrores(filtros, r.errores) : [];
            fp.avisarDe(r, {detalle: sueltos});
            return;
        }
        fp.quitarErrores(filtros);
        fp.avisar('');
        filtros.desde.value = r.datos.desde;
        filtros.hasta.value = r.datos.hasta;
        aplicada = Object.assign({}, consulta, {desde: r.datos.desde, hasta: r.datos.hasta});
        const enLaUrl = Object.assign({}, aplicada);
        delete enLaUrl.por_pagina;
        try {
            window.history.replaceState(null, '', window.location.pathname + M.busquedaDe(enLaUrl, M.FILTROS_MAYOR));
        } catch (_) { /* sin historial (vista previa): no importa */ }
        pintar(r.datos);
        if (enfocar) $('[data-fp-titulo]').focus();
    }

    /* Otra página de la consulta que se ve: sus filtros vuelven al formulario (lo escrito sin pulsar «Ver el mayor» no
       cuenta). */
    function aLaPagina(numero) {
        if (aplicada) {
            ['cuenta', 'desde', 'hasta', 'tercero_tipo', 'tercero_identificacion'].forEach(function (campo) {
                filtros[campo].value = aplicada[campo] || '';
            });
        }
        consultar(numero, true);
    }

    // ---------------------------------------------------------------- eventos y arranque

    filtros.addEventListener('submit', function (evento) {
        evento.preventDefault();
        consultar(1, true);
    });
    $('[data-fp-mes-actual]').addEventListener('click', function () {
        filtros.desde.value = '';
        filtros.hasta.value = '';
        consultar(1, true);
    });
    $('[data-fp-anterior]').addEventListener('click', function () {
        const p = M.paginas(ultima && ultima.paginacion);
        if (p.anterior) aLaPagina(p.anterior);
    });
    $('[data-fp-siguiente]').addEventListener('click', function () {
        const p = M.paginas(ultima && ultima.paginacion);
        if (p.siguiente) aLaPagina(p.siguiente);
    });

    ['desde', 'hasta', 'tercero_tipo', 'tercero_identificacion'].forEach(function (campo) {
        if (alEntrar[campo]) filtros[campo].value = alEntrar[campo];
    });
    cargarCuentas(alEntrar.cuenta).then(function () {
        if (alEntrar.cuenta) consultar(Number(alEntrar.pagina) || 1, false);
    });
}());
