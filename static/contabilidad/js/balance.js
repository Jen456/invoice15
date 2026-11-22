/* «Balance de comprobación» (recorrido contable, paquete U5). Pantalla funcional: el diseño lo hace Codex después.
   API que consume (bajo /contabilidad/api/): GET balance/?desde=&hasta=&nivel=&solo_con_saldo=1.
   Todo lo común sale de window.FpContable (static/contabilidad/js/api.js): empresa en la consulta y en el cuerpo, CSRF,
   archivos, respuestas que no son JSON, 409, errores por campo, claves de envío y formato de importes y fechas. Aquí no se
   llama a fetch ni se vuelve a escribir nada de eso. La lógica sin DOM (la consulta, las columnas de la apertura, el
   cuadre, las causas) está en mayor_comun.js (window.FpMayor). */
(function () {
    'use strict';
    const fp = window.FpContable;
    const M = window.FpMayor;
    const raiz = document.getElementById('fpBalance');
    if (!fp || !M || !raiz) return;
    const n = fp.nodo, f = fp.formato;
    const $ = function (selector) { return raiz.querySelector(selector); };
    const filtros = $('[data-fp-filtros]');
    // Lo que la URL trae (los enlaces del diario, del mayor y del asistente de apertura).
    const alEntrar = M.consultaDesde(window.location.search, M.FILTROS_BALANCE);

    function vaciar(nodo) {
        while (nodo.firstChild) nodo.removeChild(nodo.firstChild);
        return nodo;
    }

    function valores() {
        return {desde: filtros.desde.value, hasta: filtros.hasta.value, nivel: filtros.nivel.value,
            solo_con_saldo: filtros.solo_con_saldo.checked};
    }

    function importe(etiqueta, valor, extra) {
        return n('td', Object.assign({'data-label': etiqueta, class: 'text-right fp-work-money',
            text: M.esCero(valor) ? '' : f.importe(valor)}, extra || {}));
    }

    function columnasDeApertura(visibles) {
        Array.prototype.forEach.call(raiz.querySelectorAll('[data-columna="apertura"]'), function (c) { c.hidden = !visibles; });
    }

    // ---------------------------------------------------------------- la respuesta

    function fila(datos, linea, conApertura) {
        const d = M.filaDelBalance(linea, datos);
        const nombre = d.cuenta.codigo + ' · ' + d.cuenta.nombre + (d.activa ? '' : ' (desactivada)');
        const anterior = M.esCero(linea.saldo_anterior) ? '' : M.conLado(linea.saldo_anterior, f);
        return n('tr', {'data-cuenta': String(d.cuenta.id), 'data-tipo': d.cuenta.tipo, 'data-nivel': String(d.cuenta.nivel),
            class: d.grupo ? 'fp-balance-grupo' : null}, [
            n('td', {'data-label': 'Cuenta', class: 'fp-balance-cuenta', 'data-sangria': String(Math.min(d.sangria, 6))}, [
                d.mayor ? n('a', {href: fp.paginaUrl('mayor', null, d.mayor), title: 'Libro mayor de ' + d.cuenta.codigo + ' en el mismo rango',
                    text: nombre}) : n('strong', {text: nombre})]),
            n('td', {'data-label': 'Saldo anterior', class: 'text-right fp-work-money', text: anterior}),
            conApertura ? importe('Apertura debe', linea.apertura_debe, {'data-columna': 'apertura'}) : null,
            conApertura ? importe('Apertura haber', linea.apertura_haber, {'data-columna': 'apertura'}) : null,
            importe('Debe', linea.debe),
            importe('Haber', linea.haber),
            importe('Saldo deudor', linea.saldo_deudor),
            importe('Saldo acreedor', linea.saldo_acreedor)]);
    }

    function pie(datos, conApertura) {
        const t = datos.totales;
        const pieDeTabla = vaciar($('[data-fp-pie]'));
        pieDeTabla.appendChild(n('tr', {'data-fila': 'totales'}, [
            n('th', {scope: 'row', 'data-label': 'Totales', text: 'Totales (cuentas de movimiento)'}),
            n('td', {'data-label': 'Saldo anterior', class: 'text-right fp-work-money'}, [
                n('span', {class: 'd-block', text: 'Deudor ' + f.importe(t.saldo_anterior_deudor)}),
                n('span', {class: 'd-block', text: 'Acreedor ' + f.importe(t.saldo_anterior_acreedor)})]),
            conApertura ? n('td', {'data-label': 'Apertura debe', 'data-columna': 'apertura', class: 'text-right fp-work-money', text: f.importe(t.apertura_debe)}) : null,
            conApertura ? n('td', {'data-label': 'Apertura haber', 'data-columna': 'apertura', class: 'text-right fp-work-money', text: f.importe(t.apertura_haber)}) : null,
            n('td', {'data-label': 'Debe', class: 'text-right fp-work-money', 'data-total': 'debe', text: f.importe(t.debe)}),
            n('td', {'data-label': 'Haber', class: 'text-right fp-work-money', 'data-total': 'haber', text: f.importe(t.haber)}),
            n('td', {'data-label': 'Saldo deudor', class: 'text-right fp-work-money', 'data-total': 'saldo_deudor', text: f.importe(t.saldo_deudor)}),
            n('td', {'data-label': 'Saldo acreedor', class: 'text-right fp-work-money', 'data-total': 'saldo_acreedor', text: f.importe(t.saldo_acreedor)})]));
    }

    function pintarCuadre(datos) {
        const caja = vaciar($('[data-fp-cuadre]'));
        const c = M.cuadre(datos, f);
        caja.className = 'alert ' + (c.cuadra ? 'alert-success' : 'alert-danger');
        caja.setAttribute('data-cuadra', String(c.cuadra));
        caja.appendChild(n('strong', {text: c.cuadra ? 'Cuadra. ' : 'No cuadra. '}));
        caja.appendChild(n('span', {text: c.texto}));
        caja.appendChild(n('ul', {class: 'mb-0 mt-2'}, c.partes.map(function (p) {
            return n('li', {'data-parte': p.codigo, 'data-ok': String(p.ok), text: p.texto});
        })));
        caja.hidden = false;
    }

    function pintarProvisional(datos) {
        const caja = vaciar($('[data-fp-provisional]'));
        if (!datos.provisional) {
            caja.hidden = true;
            return;
        }
        caja.appendChild(n('strong', {text: 'Provisional. '}));
        caja.appendChild(n('span', {text: 'Este balance todavía no tiene todo el libro del rango:'}));
        const destinos = {apertura: 'Ir a la apertura', asientos: 'Ver los borradores', cartera: 'Ir a la cartera inicial'};
        caja.appendChild(n('ul', {class: 'mb-0 mt-2'}, M.causas(datos).map(function (c) {
            return n('li', {'data-causa': c.codigo}, [c.texto + (c.cantidad ? ' (' + c.cantidad + ')' : ''), c.pagina ? ' ' : null,
                c.pagina ? n('a', {href: fp.paginaUrl(c.pagina), text: destinos[c.pagina]}) : null]);
        })));
        caja.hidden = false;
    }

    function pintarNiveles(datos) {
        const campo = filtros.nivel;
        const elegido = datos.nivel ? String(datos.nivel) : '';
        while (campo.options.length > 1) campo.removeChild(campo.options[campo.options.length - 1]);
        M.niveles(datos).forEach(function (i) {
            campo.appendChild(n('option', {value: String(i), text: i === 1 ? '1 (los grupos principales)' : String(i)}));
        });
        if (elegido && !Array.prototype.some.call(campo.options, function (o) { return o.value === elegido; })) {
            campo.appendChild(n('option', {value: elegido, text: elegido}));
        }
        campo.value = elegido;
    }

    function pintar(datos) {
        pintarProvisional(datos);
        pintarNiveles(datos);
        filtros.solo_con_saldo.checked = !!datos.solo_con_saldo;
        const conApertura = M.conApertura(datos);
        columnasDeApertura(conApertura);
        $('[data-fp-resumen]').textContent = 'Del ' + f.fecha(datos.desde) + ' al ' + f.fecha(datos.hasta) + ': '
            + M.plural(datos.filas.length, 'cuenta', 'cuentas') + (datos.nivel ? ' hasta el nivel ' + datos.nivel : '')
            + (datos.solo_con_saldo ? ', solo con saldo o movimientos' : '') + '.'
            + (datos.fecha_corte ? ' Apertura al ' + f.fecha(datos.fecha_corte) + (conApertura ? ': en sus columnas.' : '.') : '');
        $('[data-fp-leyenda]').textContent = 'Balance de comprobación del ' + f.fecha(datos.desde) + ' al ' + f.fecha(datos.hasta);
        const cuerpo = vaciar($('[data-fp-filas]'));
        datos.filas.forEach(function (linea) { cuerpo.appendChild(fila(datos, linea, conApertura)); });
        pie(datos, conApertura);
        $('[data-fp-tabla]').hidden = !datos.filas.length;
        const vacio = vaciar($('[data-fp-vacio]'));
        if (!datos.filas.length) {
            vacio.appendChild(n('p', {class: 'mb-0', text: datos.solo_con_saldo
                ? 'Ninguna cuenta tiene saldo ni movimientos del ' + f.fecha(datos.desde) + ' al ' + f.fecha(datos.hasta) + '.'
                : 'La empresa todavía no tiene plan de cuentas.'}));
            if (!datos.solo_con_saldo) vacio.appendChild(n('p', {class: 'mb-0 mt-2'}, [n('a', {href: fp.paginaUrl('cuentas'), text: 'Ir al plan de cuentas'})]));
        }
        vacio.hidden = !!datos.filas.length;
        pintarCuadre(datos);
    }

    async function consultar(enfocar) {
        const consulta = M.consultaDelBalance(valores());
        $('[data-fp-cargando]').hidden = false;
        const r = await fp.ocupado(filtros, function () { return fp.leer(M.ruta('balance'), consulta); });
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
        try {
            window.history.replaceState(null, '', window.location.pathname + M.busquedaDe(enLaUrl, M.FILTROS_BALANCE));
        } catch (_) { /* sin historial (vista previa): no importa */ }
        pintar(r.datos);
        if (enfocar) $('#fpBalanceTablaTitulo').focus();
    }

    // ---------------------------------------------------------------- eventos y arranque

    filtros.addEventListener('submit', function (evento) {
        evento.preventDefault();
        consultar(true);
    });
    $('[data-fp-mes-actual]').addEventListener('click', function () {
        filtros.desde.value = '';
        filtros.hasta.value = '';
        consultar(true);
    });

    ['desde', 'hasta'].forEach(function (campo) {
        if (alEntrar[campo]) filtros[campo].value = alEntrar[campo];
    });
    if (alEntrar.nivel) {
        filtros.nivel.appendChild(n('option', {value: alEntrar.nivel, text: alEntrar.nivel}));
        filtros.nivel.value = alEntrar.nivel;
    }
    filtros.solo_con_saldo.checked = ['1', 'true'].indexOf(String(alEntrar.solo_con_saldo || '').toLowerCase()) !== -1;
    consultar(false);
}());
