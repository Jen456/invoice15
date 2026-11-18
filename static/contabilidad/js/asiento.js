/* «Asiento» (recorrido contable, paquete U3). Pantalla funcional: el diseño lo hace Codex después.
   API que consume (bajo /contabilidad/api/): GET diario/<id>/ · POST diario/<id>/reversar/ (P6). El id es de ASIENTO
   (fp.pagina.parametros.id), no de expediente.
   Todo lo común sale de window.FpContable (static/contabilidad/js/api.js): empresa en la consulta y en el cuerpo, CSRF,
   archivos, respuestas que no son JSON, 409, errores por campo, claves de envío y formato de importes y fechas. Aquí no se
   llama a fetch ni se vuelve a escribir nada de eso. La regla del botón «Reversar» y lo que se envía están en
   libro_comun.js (window.FpLibro: `puedeReversar`, `datosDelReverso`, `erroresDelReverso`). */
(function () {
    'use strict';
    const fp = window.FpContable;
    const L = window.FpLibro;
    const raiz = document.getElementById('fpAsiento');
    if (!fp || !L || !raiz) return;
    const n = fp.nodo, f = fp.formato;
    const $ = function (selector) { return raiz.querySelector(selector); };
    const id = fp.pagina && fp.pagina.parametros ? fp.pagina.parametros.id : null;
    const funciones = (fp.pagina && fp.pagina.funciones) || {};
    const manuales = funciones.asientos_manuales || {acciones: {}};
    const formulario = $('[data-fp-reverso]');
    const abrir = $('[data-fp-abrir-reverso]');
    // Una clave para el reverso: la misma en cada reintento (red, 5xx, 409 `reintentar`, un error de campo) y otra
    // después de un reverso hecho.
    const clavero = fp.clavero(fp.pagina.clave_sugerida);
    let asiento = null;

    function vaciar(nodo) {
        while (nodo.firstChild) nodo.removeChild(nodo.firstChild);
        return nodo;
    }

    function aAsiento(ref) {
        return n('a', {href: fp.paginaUrl('asiento', {id: ref.id}), text: 'asiento N.º ' + ref.numero});
    }

    // El rango en el que este asiento se ve en los libros: el asiento inicial, el día del corte (así su línea sale en el
    // mayor); los demás, su mes.
    function rangoDe(a) {
        return a.tipo === 'apertura' ? {desde: a.fecha, hasta: a.fecha} : L.mesDe(a.fecha);
    }

    // ---------------------------------------------------------------- la ficha

    function dato(lista, titulo, valor, codigo) {
        if (valor === null || valor === undefined || valor === '') return;
        lista.append(n('dt', {text: titulo}), n('dd', {'data-dato': codigo || null}, [valor]));
    }

    function pintarFicha(a) {
        $('[data-fp-titulo]').textContent = 'Asiento N.º ' + a.numero;
        vaciar($('[data-fp-etiquetas]')).append(
            n('span', {class: 'fp-work-tag', 'data-tipo': a.tipo, text: L.tipoDe(a)}), ' ',
            n('span', {class: 'fp-work-tag', 'data-estado': a.estado,
                'data-state': {reversado: 'descartada', reverso: 'pendiente'}[a.estado] || null, text: L.estadoDe(a)}));
        const datos = vaciar($('[data-fp-datos]'));
        dato(datos, 'Fecha', f.fecha(a.fecha), 'fecha');
        dato(datos, 'Concepto', a.concepto, 'concepto');
        dato(datos, 'Motivo', a.motivo, 'motivo');
        if (a.origen) {
            const destino = L.enlaceDelOrigen(a.origen);
            dato(datos, 'Origen', destino ? n('a', {href: fp.paginaUrl(destino.codigo, null, destino.consulta),
                text: L.textoDelOrigen(a.origen)}) : L.textoDelOrigen(a.origen), 'origen');
        }
        if (a.reversa_de) dato(datos, 'Reversa el', aAsiento(a.reversa_de), 'reversa_de');
        if (a.reversado_por) dato(datos, 'Reversado por el', aAsiento(a.reversado_por), 'reversado_por');
        dato(datos, 'Registrado por', a.creado_por + ' · ' + f.fechaHora(a.creado_en), 'creado');
        dato(datos, 'Huella', n('code', {class: 'fp-asiento-huella', text: a.huella}), 'huella');

        const nota = vaciar($('[data-fp-nota]'));
        if (a.tipo === 'apertura') {
            nota.append('Es el asiento inicial: lo registró la confirmación de la apertura contable al ' + f.fecha(a.fecha)
                + '. No se reversa desde el diario: se corrige desde la ', n('a', {href: fp.paginaUrl('apertura'), text: 'apertura contable'}), '.');
        } else if (a.tipo === 'reverso' && a.reversa_de) {
            nota.append('Es el reverso del ', aAsiento(a.reversa_de), ': deja sin efecto sus importes. Los dos siguen en el libro.');
        } else if (a.estado === 'reversado' && a.reversado_por) {
            nota.append('Este asiento quedó sin efecto con el ', aAsiento(a.reversado_por), '. Los dos siguen en el libro.');
        }
        nota.hidden = !nota.firstChild;
        $('[data-fp-ficha]').hidden = false;
    }

    function pintarLineas(a) {
        const rango = rangoDe(a);
        const filas = vaciar($('[data-fp-filas]'));
        a.lineas.forEach(function (l) {
            const tercero = L.tercero(l), documento = L.documento(l);
            filas.appendChild(n('tr', {'data-orden': String(l.orden)}, [
                n('td', {'data-label': 'N.º', text: String(l.orden)}),
                n('td', {'data-label': 'Cuenta'}, [n('a', {href: fp.paginaUrl('mayor', null, L.consultaDelMayor(l.cuenta.id, rango.desde, rango.hasta)),
                    title: 'Libro mayor de ' + l.cuenta.codigo, text: l.cuenta.codigo + ' · ' + l.cuenta.nombre})]),
                n('td', {'data-label': 'Concepto', text: l.concepto || '—'}),
                n('td', {'data-label': 'Tercero y documento'}, [tercero || documento ? n('span', {text: tercero}) : '—',
                    documento ? n('small', {text: documento}) : null]),
                n('td', {'data-label': 'Debe', class: 'text-right fp-work-money', text: l.debe === '0.00' ? '' : f.importe(l.debe)}),
                n('td', {'data-label': 'Haber', class: 'text-right fp-work-money', text: l.haber === '0.00' ? '' : f.importe(l.haber)})]));
        });
        vaciar($('[data-fp-totales]')).append(
            n('dt', {text: 'Total debe'}), n('dd', {class: 'fp-work-money', text: f.importe(a.totales.debe)}),
            n('dt', {text: 'Total haber'}), n('dd', {class: 'fp-work-money', text: f.importe(a.totales.haber)}),
            n('dt', {text: 'Cuadre'}), n('dd', {'data-cuadra': String(L.cuadra(a.totales)),
                text: L.cuadra(a.totales) ? 'Cuadra' : 'No cuadra'}));
        $('[data-fp-lineas]').hidden = false;
    }

    function pintarAcciones(a) {
        const puede = L.puedeReversar(funciones, a);
        const motivo = $('[data-fp-no-reversa]');
        let texto = '';
        if (manuales.acciones.reversar && !puede) texto = L.porQueNoSeReversa(a);
        else if (!manuales.acciones.reversar && L.reversable(a) && manuales.estado === 'modulo_pendiente') texto = manuales.texto;
        motivo.textContent = texto || '';
        motivo.hidden = !texto;
        $('[data-fp-botones]').hidden = !puede;
        if (!puede) cerrarReverso(false);
        $('[data-fp-acciones]').hidden = !puede && !texto;
    }

    function pintarNavegacion(a) {
        const rango = rangoDe(a);
        const nav = vaciar($('[data-fp-navegacion]'));
        const diario = a.tipo === 'apertura' ? L.consultaDelAsientoInicial(a.fecha) : rango;
        nav.append(
            n('a', {class: 'btn btn-outline-secondary btn-sm', 'data-enlace': 'diario', href: fp.paginaUrl('diario', null, diario),
                text: a.tipo === 'apertura' ? 'Volver al diario del corte' : 'Volver al diario del mes'}),
            n('a', {class: 'btn btn-outline-secondary btn-sm', 'data-enlace': 'balance', href: fp.paginaUrl('balance', null, rango),
                text: a.tipo === 'apertura' ? 'Balance de comprobación al corte' : 'Balance de comprobación del mes'}));
        if (manuales.acciones.ver && (a.tipo === 'manual' || a.tipo === 'ajuste')) {
            nav.appendChild(n('a', {class: 'btn btn-outline-secondary btn-sm', 'data-enlace': 'asientos',
                href: fp.paginaUrl('asientos'), text: 'Asientos manuales y borradores'}));
        }
        nav.hidden = false;
    }

    function pintar(a) {
        asiento = a;
        pintarFicha(a);
        pintarLineas(a);
        pintarAcciones(a);
        pintarNavegacion(a);
    }

    async function cargar() {
        const r = await fp.leer(L.ruta('asiento', id));
        $('[data-fp-cargando]').hidden = true;
        if (r.ok) {
            pintar(r.datos.asiento);
            return r;
        }
        const caja = fp.avisarDe(r) && document.getElementById('fpContableMensaje');
        if (r.tipo === 'no_existe' && caja) {
            caja.appendChild(n('a', {class: 'd-block mt-2', href: fp.paginaUrl('diario'), text: 'Volver al libro diario'}));
        }
        return r;
    }

    // ---------------------------------------------------------------- el reverso

    function abrirReverso() {
        formulario.hidden = false;
        abrir.setAttribute('aria-expanded', 'true');
        formulario.motivo.focus();
    }

    function cerrarReverso(enfocar) {
        formulario.hidden = true;
        abrir.setAttribute('aria-expanded', 'false');
        fp.quitarErrores(formulario);
        if (enfocar) abrir.focus();
    }

    function conEnlace(caja, ref, antes) {
        if (caja && ref) caja.appendChild(n('p', {class: 'mb-0 mt-2'}, [antes, aAsiento(ref), '.']));
    }

    abrir.addEventListener('click', abrirReverso);
    $('[data-fp-cancelar-reverso]').addEventListener('click', function () { cerrarReverso(true); });

    formulario.addEventListener('submit', function (evento) {
        evento.preventDefault();
        fp.ocupado(formulario, async function () {
            const datos = L.datosDelReverso({motivo: formulario.motivo.value, fecha: formulario.fecha.value});
            const r = await fp.enviar(L.ruta('reversar', id), datos, {clavero: clavero});
            if (r.ok) {
                formulario.reset();
                cerrarReverso(false);
                const reverso = r.datos.reverso;
                await cargar();
                const caja = fp.avisar((r.datos.repetido ? 'El reverso ya estaba registrado: ' : 'Se registró el reverso: ')
                    + 'asiento N.º ' + reverso.numero + ' del ' + f.fecha(reverso.fecha) + '.', 'exito');
                conEnlace(caja, reverso, 'Ver el ');
                return;
            }
            const deCampo = L.erroresDelReverso(r);
            if (deCampo) {
                const sueltos = fp.pintarErrores(formulario, deCampo);
                fp.avisar(r.texto, 'error', {detalle: sueltos});
                return;
            }
            if (r.codigo === 'ya_reversado' || r.codigo === 'no_reversable') {
                // Otra persona lo reversó, o el asiento ya no lo admite: se vuelve a leer y se dice por qué.
                await cargar();
                const caja = fp.avisarDe(r) && document.getElementById('fpContableMensaje');
                if (r.datos && r.datos.reverso) conEnlace(caja, r.datos.reverso, 'Su reverso es el ');
                return;
            }
            fp.avisarDe(r);   // empresa cambiada, sesión, CSRF, 413, red, servidor, permiso, licencia…
        });
    });

    if (id === null || id === undefined) {
        $('[data-fp-cargando]').hidden = true;
        fp.avisar('Falta el número del asiento en la dirección.', 'error');
        return;
    }
    cargar();
}());
