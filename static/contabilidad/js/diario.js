/* «Libro diario» (recorrido contable, paquete U3). Pantalla funcional: el diseño lo hace Codex después.
   API que consume (bajo /contabilidad/api/): GET diario/ · GET integridad/ · GET cuentas/ (el selector de cuenta).
   El reverso se hace desde la ficha de cada asiento (asiento.js: POST diario/<id>/reversar/).
   Todo lo común sale de window.FpContable (static/contabilidad/js/api.js): empresa en la consulta y en el cuerpo, CSRF,
   archivos, respuestas que no son JSON, 409, errores por campo, claves de envío y formato de importes y fechas. Aquí no se
   llama a fetch ni se vuelve a escribir nada de eso. La lógica sin DOM (la consulta, las rutas, los textos de tipos y
   estados) está en libro_comun.js (window.FpLibro). */
(function () {
    'use strict';
    const fp = window.FpContable;
    const L = window.FpLibro;
    const raiz = document.getElementById('fpDiario');
    if (!fp || !L || !raiz) return;
    const n = fp.nodo, f = fp.formato;
    const $ = function (selector) { return raiz.querySelector(selector); };
    const filtros = $('[data-fp-filtros]');
    const integridad = $('[data-fp-integridad]');
    // Las pestañas de arriba (de la base) ya llevan a los asientos manuales y al asiento nuevo.
    const funciones = (fp.pagina && fp.pagina.funciones) || {};
    // Lo que la URL trae además de los filtros del formulario (el origen de un asiento, desde otra pantalla).
    const alEntrar = L.consultaDesde(window.location.search);
    const extra = {origen_tipo: alEntrar.origen_tipo, origen_id: alEntrar.origen_id};
    let ultima = null;   // la última respuesta buena (rango y paginación)
    let aplicados = null;   // sus filtros (FpLibro.filtrosAplicados): los que repite la paginación

    function vaciar(nodo) {
        while (nodo.firstChild) nodo.removeChild(nodo.firstChild);
        return nodo;
    }

    function valores() {
        return {desde: filtros.desde.value, hasta: filtros.hasta.value, tipo: filtros.tipo.value, cuenta: filtros.cuenta.value};
    }

    // ---------------------------------------------------------------- selector de cuentas

    async function cargarCuentas(elegida) {
        const campo = filtros.cuenta;
        const r = await fp.leer(L.ruta('cuentas'));
        if (!r.ok) {
            // Sin permiso de ver el plan (o cualquier otro rechazo): el filtro queda solo con lo que traiga la URL.
            if (elegida) campo.appendChild(n('option', {value: elegida, text: 'Cuenta n.º ' + elegida}));
            else $('[data-fp-campo-cuenta]').hidden = true;
            campo.value = elegida || '';
            return;
        }
        (r.datos.cuentas || []).filter(function (c) { return c.tipo === 'movimiento'; }).forEach(function (c) {
            campo.appendChild(n('option', {value: String(c.id), text: c.codigo + ' · ' + c.nombre + (c.activa ? '' : ' (desactivada)')}));
        });
        // Una cuenta de la URL que no está en la lista (de grupo, de otra empresa): se envía igual y el servidor responde.
        if (elegida && !Array.prototype.some.call(campo.options, function (o) { return o.value === elegida; })) {
            campo.appendChild(n('option', {value: elegida, text: 'Cuenta n.º ' + elegida}));
        }
        campo.value = elegida || '';
    }

    // ---------------------------------------------------------------- un asiento

    function etiqueta(texto, estado) {
        return n('span', {class: 'fp-work-tag', 'data-state': estado || null, text: texto});
    }

    function estadoVisible(asiento) {
        return {vigente: null, reversado: 'descartada'}[asiento.estado] || null;
    }

    function enlaceDelMayor(cuenta, desde, hasta) {
        return n('a', {href: fp.paginaUrl('mayor', null, L.consultaDelMayor(cuenta.id, desde, hasta)),
            title: 'Libro mayor de ' + cuenta.codigo + ' en el mismo rango', text: cuenta.codigo + ' · ' + cuenta.nombre});
    }

    function filaDeLinea(linea, desde, hasta) {
        const tercero = L.tercero(linea), documento = L.documento(linea);
        return n('tr', {'data-orden': String(linea.orden)}, [
            n('td', {'data-label': 'Cuenta'}, [enlaceDelMayor(linea.cuenta, desde, hasta)]),
            n('td', {'data-label': 'Concepto', text: linea.concepto || '—'}),
            n('td', {'data-label': 'Tercero y documento'}, [tercero || documento ? n('span', {text: tercero}) : '—',
                documento ? n('small', {text: documento}) : null]),
            n('td', {'data-label': 'Debe', class: 'text-right fp-work-money', text: linea.debe === '0.00' ? '' : f.importe(linea.debe)}),
            n('td', {'data-label': 'Haber', class: 'text-right fp-work-money', text: linea.haber === '0.00' ? '' : f.importe(linea.haber)})]);
    }

    function relacion(asiento) {
        if (asiento.reversa_de) {
            return n('span', {}, ['Reversa el ', n('a', {href: fp.paginaUrl('asiento', {id: asiento.reversa_de.id}),
                text: 'asiento N.º ' + asiento.reversa_de.numero}), '.']);
        }
        if (asiento.reversado_por) {
            return n('span', {}, ['Reversado por el ', n('a', {href: fp.paginaUrl('asiento', {id: asiento.reversado_por.id}),
                text: 'asiento N.º ' + asiento.reversado_por.numero}), '.']);
        }
        return null;
    }

    function articulo(asiento, desde, hasta) {
        const origen = L.textoDelOrigen(asiento.origen);
        return n('article', {class: 'fp-libro-asiento', 'data-asiento': String(asiento.id), 'data-tipo': asiento.tipo,
            'data-estado': asiento.estado}, [
            n('header', {class: 'fp-libro-asiento-cabecera'}, [
                n('h3', {class: 'mb-0'}, [n('a', {href: fp.paginaUrl('asiento', {id: asiento.id}), text: 'Asiento N.º ' + asiento.numero})]),
                n('span', {class: 'fp-libro-fecha', text: f.fecha(asiento.fecha)}),
                etiqueta(L.tipoDe(asiento)),
                // Un reverso ya lo dice su tipo: no se repite la etiqueta.
                asiento.estado === 'reverso' ? null : etiqueta(L.estadoDe(asiento), estadoVisible(asiento))]),
            n('p', {class: 'mb-1', text: asiento.concepto}),
            origen || asiento.motivo || asiento.reversa_de || asiento.reversado_por
                ? n('p', {class: 'text-muted small mb-2'}, [origen ? 'Origen: ' + origen + '. ' : '',
                    asiento.motivo ? 'Motivo: ' + asiento.motivo + '. ' : '', relacion(asiento)]) : null,
            n('div', {class: 'table-responsive'}, [n('table', {class: 'table fp-work-cards fp-libro-lineas'}, [
                n('caption', {class: 'sr-only', text: 'Líneas del asiento N.º ' + asiento.numero}),
                n('thead', {}, [n('tr', {}, [n('th', {scope: 'col', text: 'Cuenta'}), n('th', {scope: 'col', text: 'Concepto'}),
                    n('th', {scope: 'col', text: 'Tercero y documento'}), n('th', {scope: 'col', class: 'text-right', text: 'Debe'}),
                    n('th', {scope: 'col', class: 'text-right', text: 'Haber'})])]),
                n('tbody', {}, asiento.lineas.map(function (l) { return filaDeLinea(l, desde, hasta); }))])]),
            n('p', {class: 'fp-libro-asiento-total'}, ['Total: debe ', n('strong', {class: 'fp-work-money', text: f.importe(asiento.totales.debe)}),
                ' · haber ', n('strong', {class: 'fp-work-money', text: f.importe(asiento.totales.haber)})])]);
    }

    // ---------------------------------------------------------------- la respuesta

    function pintarProvisional(datos) {
        const caja = vaciar($('[data-fp-provisional]'));
        if (!datos.provisional) {
            caja.hidden = true;
            return;
        }
        caja.appendChild(n('strong', {text: 'Provisional. '}));
        caja.appendChild(n('span', {text: 'Este rango del libro todavía no está completo:'}));
        const destinos = {apertura: 'Ir a la apertura', asientos: 'Ver los borradores', cartera: 'Ir a la cartera inicial'};
        caja.appendChild(n('ul', {class: 'mb-0 mt-2'}, L.causas(datos, funciones).map(function (c) {
            return n('li', {'data-causa': c.codigo}, [c.texto, c.pagina ? ' ' : null,
                c.pagina ? n('a', {href: fp.paginaUrl(c.pagina), text: destinos[c.pagina]}) : null]);
        })));
        caja.hidden = false;
    }

    function pintarEnlaces(datos, consulta) {
        const nav = vaciar($('[data-fp-enlaces]'));
        const rango = {desde: datos.desde, hasta: datos.hasta};
        nav.appendChild(n('a', {class: 'btn btn-outline-secondary btn-sm', 'data-enlace': 'mayor',
            href: fp.paginaUrl('mayor', null, consulta.cuenta ? L.consultaDelMayor(consulta.cuenta, datos.desde, datos.hasta) : rango),
            text: consulta.cuenta ? 'Libro mayor de esta cuenta' : 'Libro mayor'}));
        nav.appendChild(n('a', {class: 'btn btn-outline-secondary btn-sm', 'data-enlace': 'balance',
            href: fp.paginaUrl('balance', null, rango), text: 'Balance de comprobación del rango'}));
    }

    function pintarOrigen() {
        const nota = vaciar($('[data-fp-origen]'));
        if (!extra.origen_tipo && !extra.origen_id) {
            nota.hidden = true;
            return;
        }
        nota.appendChild(n('span', {text: 'Solo los asientos de ' + (L.textoDelOrigen({tipo: extra.origen_tipo || ''}) || 'un origen')
            + (extra.origen_id ? ' n.º ' + extra.origen_id : '') + '. '}));
        nota.appendChild(n('button', {type: 'button', class: 'btn btn-link p-0 align-baseline', text: 'Quitar este filtro',
            onclick: function () { extra.origen_tipo = extra.origen_id = undefined; pintarOrigen(); consultar(1, true); }}));
        nota.hidden = false;
    }

    function pintar(datos, consulta) {
        ultima = datos;
        pintarProvisional(datos);
        pintarEnlaces(datos, consulta);
        const p = L.paginas(datos.paginacion);
        $('[data-fp-resumen]').textContent = 'Del ' + f.fecha(datos.desde) + ' al ' + f.fecha(datos.hasta) + ': '
            + L.plural(datos.totales.asientos, 'asiento', 'asientos') + '.';
        const totales = vaciar($('[data-fp-totales]'));
        totales.append(n('dt', {text: 'Debe del rango'}), n('dd', {class: 'fp-work-money', text: f.importe(datos.totales.debe)}),
            n('dt', {text: 'Haber del rango'}), n('dd', {class: 'fp-work-money', text: f.importe(datos.totales.haber)}));
        totales.hidden = !datos.totales.asientos;
        const lista = vaciar($('[data-fp-asientos]'));
        datos.asientos.forEach(function (a) { lista.appendChild(articulo(a, datos.desde, datos.hasta)); });
        const vacio = vaciar($('[data-fp-vacio]'));
        if (!datos.asientos.length) {
            const sinInicio = L.causas(datos, funciones).some(function (c) { return c.codigo === 'inicio_sin_configurar'; });
            vacio.appendChild(n('p', {class: 'mb-0', text: datos.totales.asientos
                ? 'Esta página ya no tiene asientos.'
                : 'No hay asientos del ' + f.fecha(datos.desde) + ' al ' + f.fecha(datos.hasta) + ' con estos filtros.'}));
            if (datos.totales.asientos) {
                // Una página más allá de la última (una URL vieja o escrita a mano): la primera de los mismos filtros.
                vacio.appendChild(n('button', {type: 'button', class: 'btn btn-outline-secondary btn-sm mt-2',
                    'data-fp-primera': true, text: 'Ir a la primera página', onclick: function () { aLaPagina(1); }}));
            }
            if (sinInicio) {
                vacio.appendChild(n('p', {class: 'mb-0 mt-2'}, ['El libro empieza con la apertura contable. ',
                    n('a', {href: fp.paginaUrl('apertura'), text: 'Ir a la apertura'})]));
            }
        }
        vacio.hidden = !!datos.asientos.length;
        const nav = $('[data-fp-paginacion]');
        nav.hidden = p.paginas <= 1;
        $('[data-fp-pagina]').textContent = p.texto;
        $('[data-fp-anterior]').disabled = !p.anterior;
        $('[data-fp-siguiente]').disabled = !p.siguiente;
        if (!integridad.anio.value) integridad.anio.value = datos.desde.slice(0, 4);
    }

    async function consultar(pagina, enfocar) {
        const consulta = L.consultaDelDiario(valores(), extra, pagina);
        $('[data-fp-cargando]').hidden = false;
        const r = await fp.ocupado(filtros, function () { return fp.leer(L.ruta('diario'), consulta); });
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
        const enLaUrl = Object.assign({}, consulta, {desde: r.datos.desde, hasta: r.datos.hasta});
        delete enLaUrl.por_pagina;
        try {
            window.history.replaceState(null, '', window.location.pathname + L.busquedaDe(enLaUrl));
        } catch (_) { /* sin historial (vista previa): no importa */ }
        aplicados = L.filtrosAplicados(consulta, r.datos);
        pintar(r.datos, consulta);
        if (enfocar) $('#fpDiarioAsientosTitulo').focus();
    }

    /* Otra página de la consulta que se está viendo: los filtros que aplicó la última respuesta buena vuelven al
       formulario (lo escrito sin pulsar «Ver asientos» no cuenta) y se piden con esa página. */
    function aLaPagina(numero) {
        if (aplicados) {
            Object.keys(aplicados).forEach(function (campo) { filtros[campo].value = aplicados[campo]; });
        }
        consultar(numero, true);
    }

    // ---------------------------------------------------------------- comprobación del libro

    function pintarComprobacion(datos) {
        const lista = vaciar($('[data-fp-comprobaciones]'));
        const malas = datos.comprobaciones.filter(function (c) { return !c.ok; });
        const resumen = $('[data-fp-integridad-resumen]');
        resumen.textContent = 'Ejercicio ' + datos.anio + ': ' + L.plural(datos.asientos, 'asiento', 'asientos') + '. '
            + (malas.length ? L.plural(malas.length, 'comprobación con observaciones', 'comprobaciones con observaciones') + '.'
                : 'Todas las comprobaciones están bien.');
        resumen.hidden = false;
        datos.comprobaciones.forEach(function (c) {
            lista.appendChild(n('li', {'data-comprobacion': c.codigo, 'data-ok': String(c.ok)}, [
                n('span', {class: 'fp-work-tag', 'data-state': c.ok ? 'completada' : 'pendiente', text: c.ok ? 'Bien' : 'Revisar'}), ' ',
                n('span', {text: L.textoDeComprobacion(c)}),
                c.detalle.length ? n('ul', {class: 'mt-2 mb-0'}, c.detalle.map(function (d) {
                    const texto = L.detalleDeComprobacion(d);
                    return n('li', {}, [d && d.asiento ? n('a', {href: fp.paginaUrl('asiento', {id: d.asiento.id}),
                        text: 'Asiento N.º ' + d.asiento.numero}) : null, d && d.asiento && texto ? ': ' : '', texto]);
                })) : null]));
        });
        lista.hidden = false;
    }

    integridad.addEventListener('submit', function (evento) {
        evento.preventDefault();
        fp.ocupado(integridad, async function () {
            const r = await fp.leer(L.ruta('integridad'), {anio: integridad.anio.value});
            if (!r.ok) {
                const sueltos = r.tipo === 'validacion' ? fp.pintarErrores(integridad, r.errores) : [];
                fp.avisarDe(r, {detalle: sueltos});
                return;
            }
            fp.quitarErrores(integridad);
            pintarComprobacion(r.datos);
        });
    });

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
        const p = L.paginas(ultima && ultima.paginacion);
        if (p.anterior) aLaPagina(p.anterior);
    });
    $('[data-fp-siguiente]').addEventListener('click', function () {
        const p = L.paginas(ultima && ultima.paginacion);
        if (p.siguiente) aLaPagina(p.siguiente);
    });

    ['desde', 'hasta', 'tipo'].forEach(function (campo) {
        if (alEntrar[campo]) filtros[campo].value = alEntrar[campo];
    });
    pintarOrigen();
    cargarCuentas(alEntrar.cuenta).then(function () { consultar(Number(alEntrar.pagina) || 1, false); });
}());
