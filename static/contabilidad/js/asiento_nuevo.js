/* «Nuevo asiento» (recorrido contable, paquete U5). Pantalla funcional: el diseño lo hace Codex después.
   API que consume (bajo /contabilidad/api/): POST asientos/manuales/ · PATCH asientos/manuales/<id>/ ·
   POST asientos/<id>/confirmar/ · POST asientos/manuales/<id>/descartar/ · GET asientos/<id>/ ·
   POST diario/<asiento>/reversar/ · GET cuentas/ (las cuentas de las líneas).
   Sin parámetros, el alta; con ?expediente=<id>, ese borrador (para editarlo, confirmarlo o descartarlo) o el asiento ya
   registrado (para verlo y reversarlo).
   Todo lo común sale de window.FpContable (static/contabilidad/js/api.js): empresa en la consulta y en el cuerpo, CSRF,
   archivos, respuestas que no son JSON, 409, errores por campo, claves de envío y formato de importes y fechas. Aquí no se
   llama a fetch ni se vuelve a escribir nada de eso. La lógica sin DOM (lo que se envía, qué hacer con cada respuesta,
   quién puede qué) está en asientos_comun.js (window.FpAsientos); la del reverso, en libro_comun.js (window.FpLibro). */
(function () {
    'use strict';
    const fp = window.FpContable;
    const A = window.FpAsientos;
    const L = window.FpLibro;
    const raiz = document.getElementById('fpAsientoNuevo');
    if (!fp || !A || !L || !raiz) return;
    const n = fp.nodo, f = fp.formato;
    const $ = function (selector) { return raiz.querySelector(selector); };
    const formulario = $('[data-fp-borrador]');
    const cuerpo = $('[data-lista="lineas"]');
    const descarte = $('[data-fp-descarte]');
    const reverso = $('[data-fp-reverso]');
    const funciones = (fp.pagina && fp.pagina.funciones) || {};
    // Los campos del encabezado, por su id: `concepto` también es el nombre del concepto de cada línea.
    const campos = {tipo: $('#fpAsientoTipo'), fecha: $('#fpAsientoFecha'), concepto: $('#fpAsientoConcepto'),
        motivo: $('#fpAsientoMotivo'), referencia: $('#fpAsientoReferencia')};
    // La clave del alta: la misma en cada reintento (el doble clic, una respuesta perdida) y otra tras un éxito.
    const claveroAlta = fp.clavero(fp.pagina.clave_sugerida);
    const claveroConfirmar = fp.clavero();
    const claveroReverso = fp.clavero();
    let expediente = null;   // el último que respondió el servidor (null: todavía no se guardó)
    let historial = [];
    let indice = A.indiceDeCuentas([]);
    let secuencia = 0;

    function vaciar(nodo) {
        while (nodo.firstChild) nodo.removeChild(nodo.firstChild);
        return nodo;
    }

    function idDeLaUrl() {
        const valor = new URLSearchParams(window.location.search).get('expediente');
        return valor && /^\d{1,18}$/.test(valor.trim()) ? valor.trim() : null;
    }

    function ponerEnLaUrl(id) {
        try {
            window.history.replaceState(null, '', window.location.pathname + '?expediente=' + encodeURIComponent(id));
        } catch (_) { /* sin historial (vista previa): no importa */ }
    }

    // ---------------------------------------------------------------- las líneas

    function control(etiqueta, id, campo) {
        return [n('label', {for: id, class: 'sr-only', text: etiqueta}), campo];
    }

    function opcionesDeTercero(elegido) {
        return [n('option', {value: '', text: 'Sin tercero'})].concat(Object.keys(A.TERCEROS).map(function (t) {
            return n('option', {value: t, text: A.TERCEROS[t], selected: t === elegido});
        }));
    }

    function opcionesTributarias(elegido) {
        return [n('option', {value: '', text: 'Sin concepto tributario'})].concat(A.CONCEPTOS_TRIBUTARIOS.map(function (c) {
            return n('option', {value: c[0], text: c[1], selected: c[0] === elegido});
        }));
    }

    function fila(valores, soloLectura) {
        const v = valores || {};
        const id = 'fpLinea' + (++secuencia);
        const desactivado = soloLectura ? true : null;
        const conTercero = !!(v.tercero_tipo || v.tercero_identificacion || v.tercero_nombre || v.concepto_tributario);
        const tr = n('tr', {'data-fila': ''}, [
            n('td', {'data-label': 'Cuenta'}, control('Cuenta', id + 'Cuenta', n('input', {type: 'text', id: id + 'Cuenta',
                name: 'cuenta', 'data-campo': 'cuenta_id', class: 'form-control', list: 'fpAsientoCuentas', autocomplete: 'off',
                value: v.cuenta || '', disabled: desactivado})).concat([n('div', {class: 'fp-asiento-nuevo-aviso',
                'data-fp-aviso-linea': true, hidden: true})])),
            n('td', {'data-label': 'Debe', class: 'text-right'}, control('Debe', id + 'Debe', n('input', {type: 'text',
                id: id + 'Debe', name: 'debe', class: 'form-control', inputmode: 'decimal', autocomplete: 'off',
                value: v.debe || '', disabled: desactivado}))),
            n('td', {'data-label': 'Haber', class: 'text-right'}, control('Haber', id + 'Haber', n('input', {type: 'text',
                id: id + 'Haber', name: 'haber', class: 'form-control', inputmode: 'decimal', autocomplete: 'off',
                value: v.haber || '', disabled: desactivado}))),
            n('td', {'data-label': 'Concepto de la línea'}, control('Concepto de la línea', id + 'Concepto', n('input', {type: 'text',
                id: id + 'Concepto', name: 'concepto', class: 'form-control', maxlength: String(A.LIMITES.concepto_linea),
                autocomplete: 'off', value: v.concepto || '', disabled: desactivado}))),
            n('td', {'data-label': 'Tercero y concepto tributario'}, [n('details', {open: conTercero || null}, [
                n('summary', {text: conTercero ? 'Tercero y concepto tributario' : 'Añadir tercero o concepto'}),
                n('fieldset', {'data-campo': 'tercero', class: 'fp-asiento-nuevo-tercero', disabled: desactivado}, [
                    n('legend', {class: 'sr-only', text: 'Tercero de la línea'}),
                    n('label', {for: id + 'TerceroTipo', text: 'Tipo de tercero'}),
                    n('select', {id: id + 'TerceroTipo', name: 'tercero_tipo', class: 'form-control'}, opcionesDeTercero(v.tercero_tipo)),
                    n('label', {for: id + 'TerceroId', text: 'Identificación'}),
                    n('input', {type: 'text', id: id + 'TerceroId', name: 'tercero_identificacion', class: 'form-control',
                        maxlength: String(A.LIMITES.identificacion), autocomplete: 'off', value: v.tercero_identificacion || ''}),
                    n('label', {for: id + 'TerceroNombre', text: 'Nombre'}),
                    n('input', {type: 'text', id: id + 'TerceroNombre', name: 'tercero_nombre', class: 'form-control',
                        maxlength: String(A.LIMITES.nombre), autocomplete: 'off', value: v.tercero_nombre || ''})]),
                n('label', {for: id + 'Tributario', text: 'Concepto tributario'}),
                n('select', {id: id + 'Tributario', name: 'concepto_tributario', class: 'form-control', disabled: desactivado},
                    opcionesTributarias(v.concepto_tributario))])]),
            n('td', {'data-label': 'Quitar', class: 'fp-asiento-nuevo-quitar'}, soloLectura ? [] : [n('button', {type: 'button', class: 'btn btn-outline-secondary btn-sm',
                'data-fp-quitar': true, 'aria-label': 'Quitar esta línea', text: 'Quitar',
                onclick: function () { quitarFila(tr); }})])]);
        return tr;
    }

    function numerarFilas() {
        Array.prototype.forEach.call(cuerpo.querySelectorAll('tr[data-fila]'), function (tr, i) {
            tr.setAttribute('data-fila', String(i));
        });
    }

    function quitarFila(tr) {
        if (cuerpo.querySelectorAll('tr[data-fila]').length <= 2) {
            fp.avisar('Un asiento lleva al menos dos líneas: vacía esta o cambia su cuenta.', 'aviso');
            return;
        }
        cuerpo.removeChild(tr);
        numerarFilas();
        pintarTotales();
        const primera = cuerpo.querySelector('input[name="cuenta"]');
        if (primera) primera.focus();
    }

    function agregarFila(valores, soloLectura) {
        cuerpo.appendChild(fila(valores, soloLectura));
        numerarFilas();
    }

    function leerFilas() {
        return Array.prototype.map.call(cuerpo.querySelectorAll('tr[data-fila]'), function (tr) {
            const valor = function (nombre) { const c = tr.querySelector('[name="' + nombre + '"]'); return c ? c.value : ''; };
            return {cuenta: valor('cuenta'), debe: valor('debe'), haber: valor('haber'), concepto: valor('concepto'),
                tercero_tipo: valor('tercero_tipo'), tercero_identificacion: valor('tercero_identificacion'),
                tercero_nombre: valor('tercero_nombre'), concepto_tributario: valor('concepto_tributario')};
        });
    }

    function valores() {
        return {tipo: campos.tipo.value, fecha: campos.fecha.value, concepto: campos.concepto.value,
            motivo: campos.motivo.value, referencia: campos.referencia.value};
    }

    function pintarTotales() {
        const t = A.totalesEscritos(leerFilas(), f);
        const caja = vaciar($('[data-fp-totales]'));
        caja.append(
            n('dt', {text: 'Debe'}), n('dd', {class: 'fp-work-money', 'data-total': 'debe', text: f.importe(t.debe)}),
            n('dt', {text: 'Haber'}), n('dd', {class: 'fp-work-money', 'data-total': 'haber', text: f.importe(t.haber)}),
            n('dt', {text: 'Diferencia'}), n('dd', {class: 'fp-work-money', 'data-total': 'diferencia', 'data-cuadra': String(t.cuadra),
                text: t.cuadra ? 'Cuadra' : f.importe(t.diferencia) + (t.completos ? '' : ' (hay importes por corregir)')}));
    }

    /* Los avisos `cuenta_con_detalle` (H7) junto a la línea de esa cuenta, con el texto del servidor tal cual. */
    function pintarAvisos() {
        const por = A.avisosPorCuenta(expediente);
        Array.prototype.forEach.call(cuerpo.querySelectorAll('tr[data-fila]'), function (tr) {
            const celda = tr.querySelector('[data-fp-aviso-linea]');
            const cuenta = A.cuentaDe(tr.querySelector('[name="cuenta"]').value, indice);
            const textos = cuenta ? por[cuenta.id] || [] : [];
            vaciar(celda);
            textos.forEach(function (t) { celda.appendChild(n('p', {class: 'mb-0', 'data-aviso': 'cuenta_con_detalle', text: t})); });
            celda.hidden = !textos.length;
        });
    }

    function llenarFormulario(datos, soloLectura) {
        campos.tipo.value = datos.tipo || 'manual';
        campos.fecha.value = datos.fecha || '';
        campos.concepto.value = datos.concepto || '';
        campos.motivo.value = datos.motivo || '';
        campos.referencia.value = datos.referencia || '';
        Object.keys(campos).forEach(function (c) { campos[c].disabled = !!soloLectura; });
        vaciar(cuerpo);
        const lineas = datos.lineas && datos.lineas.length ? datos.lineas : (soloLectura ? [] : [{}, {}]);
        lineas.forEach(function (l) { agregarFila(l, soloLectura); });
        if (!soloLectura) while (cuerpo.querySelectorAll('tr[data-fila]').length < 2) agregarFila({}, false);
        fp.quitarErrores(formulario);
        pintarTotales();
        pintarAvisos();
    }

    function pintarCuentas(cuentas) {
        const lista = vaciar(document.getElementById('fpAsientoCuentas') || n('datalist'));
        indice = A.indiceDeCuentas(cuentas, expediente ? A.cuentasDe(expediente) : []);
        indice.opciones.forEach(function (o) { lista.appendChild(n('option', {value: o.valor})); });
    }

    // ---------------------------------------------------------------- el expediente

    function dato(clave, etiqueta, contenido) {
        return [n('dt', {text: etiqueta}), n('dd', {'data-dato': clave}, Array.isArray(contenido) ? contenido : [contenido])];
    }

    function pintarExpediente() {
        const e = expediente;
        const seccion = $('[data-fp-expediente]');
        const etiquetas = vaciar($('[data-fp-etiquetas]'));
        const datos = vaciar($('[data-fp-datos]'));
        const historialCaja = vaciar($('[data-fp-historial]'));
        const enlaces = vaciar($('[data-fp-enlaces]'));
        const excepciones = vaciar($('[data-fp-excepciones]'));
        seccion.hidden = !e;
        if (!e) return;
        $('[data-fp-titulo]').textContent = (A.esManual(e) ? (e.estado === 'borrador' ? 'Borrador' : A.origenDe(e)) : A.origenDe(e))
            + ' · expediente N.º ' + e.id;
        etiquetas.appendChild(n('span', {class: 'fp-work-tag', 'data-state': A.marcaDe(e), 'data-estado': e.estado, text: A.estadoDe(e)}));
        etiquetas.appendChild(n('span', {class: 'fp-work-tag', text: A.origenDe(e)}));
        if (A.sinRespaldo(e)) {
            etiquetas.appendChild(n('span', {class: 'fp-work-tag', 'data-state': 'pendiente', 'data-fp-sin-respaldo': true,
                text: 'Sin respaldo'}));
        }
        const filas = [];
        filas.push(dato('fecha', 'Fecha', f.fecha(e.fecha)));
        filas.push(dato('importe', 'Importe', f.importe(e.importe)));
        if (A.esManual(e)) {
            filas.push(dato('referencia', 'Referencia', e.referencia ? e.referencia
                : 'Sin referencia: el asiento queda marcado «Sin respaldo» en la lista y en el expediente.'));
        }
        filas.push(dato('version', 'Versión', String(e.version)));
        filas.push(dato('creado', 'Registrado por', (e.creado_por || '—') + ' · ' + f.fechaHora(e.creado_en)));
        if (e.confirmado_en) filas.push(dato('confirmado', 'Confirmado por', (e.confirmado_por || '—') + ' · ' + f.fechaHora(e.confirmado_en)));
        if (e.asiento) {
            filas.push(dato('asiento', 'Asiento del libro', [n('a', {href: fp.paginaUrl('asiento', {id: e.asiento.id}),
                text: 'N.º ' + e.asiento.numero}), ' · ' + f.fecha(e.asiento.fecha)]));
        }
        if (e.reverso) {
            filas.push(dato('reverso', 'Reversado por', [n('a', {href: fp.paginaUrl('asiento', {id: e.reverso.id}),
                text: 'N.º ' + e.reverso.numero}), ' · ' + f.fecha(e.reverso.fecha)]));
        }
        if (e.descarte) {
            filas.push(dato('descarte', 'Descartado', (e.descarte.motivo || '') + ' · ' + (e.descarte.por || '—') + ' · '
                + f.fechaHora(e.descarte.en)));
        }
        filas.forEach(function (par) { datos.append(par[0], par[1]); });
        const bloquean = (e.excepciones || []).filter(function (x) { return x.nivel === 'bloquea'; });
        if (bloquean.length && e.estado === 'borrador') {
            excepciones.appendChild(n('strong', {text: 'Todavía no se puede confirmar. '}));
            bloquean.forEach(function (x) { excepciones.appendChild(n('span', {'data-excepcion': x.codigo, text: x.texto + ' '})); });
            excepciones.hidden = false;
        } else {
            excepciones.hidden = true;
        }
        historial.forEach(function (h) {
            historialCaja.appendChild(n('li', {'data-asiento': String(h.id)}, [n('a', {href: fp.paginaUrl('asiento', {id: h.id}),
                text: (h.tipo === 'reverso' ? 'Reverso N.º ' : 'Asiento N.º ') + h.numero}), ' · ' + f.fecha(h.fecha) + ' · ' + h.concepto,
            h.motivo ? n('small', {text: 'Motivo: ' + h.motivo}) : null]));
        });
        historialCaja.hidden = !historial.length;
        if (!A.esManual(e)) {
            enlaces.appendChild(n('a', {class: 'btn btn-outline-secondary btn-sm', 'data-enlace': 'cartera', href: fp.paginaUrl('cartera'),
                text: 'Ver en la cartera inicial'}));
        }
        if (e.asiento) {
            const rango = A.mesDe(e.asiento.fecha) || {};
            A.cuentasDe(e).forEach(function (c) {
                enlaces.appendChild(n('a', {class: 'btn btn-outline-secondary btn-sm', 'data-enlace': 'mayor',
                    href: fp.paginaUrl('mayor', null, {cuenta: c.id, desde: rango.desde, hasta: rango.hasta}),
                    text: 'Mayor de ' + c.codigo + ' · ' + c.nombre}));
            });
            enlaces.appendChild(n('a', {class: 'btn btn-outline-secondary btn-sm', 'data-enlace': 'balance',
                href: fp.paginaUrl('balance', null, {desde: rango.desde, hasta: rango.hasta}), text: 'Balance de comprobación del mes'}));
        }
        enlaces.hidden = !enlaces.firstChild;
    }

    /* La pantalla entera según el modo (nuevo, editar, ver): el expediente arriba, el formulario (escribible o no) y los
       botones que el rol y el expediente admiten. `conservar`: no tocar lo escrito (tras un 409 que no lo invalida). */
    function pintarModo(conservar) {
        const modo = A.modo(funciones, expediente);
        const botones = A.botones(funciones, expediente);
        $('[data-fp-cargando]').hidden = true;
        pintarExpediente();
        const sinPermiso = $('[data-fp-sin-permiso]');
        sinPermiso.hidden = modo !== 'sin_permiso';
        if (modo === 'sin_permiso') {
            const acceso = fp.pagina.acceso || {};
            sinPermiso.textContent = acceso.estado === 'disponible'
                ? 'Tu rol puede ver los asientos manuales, pero no registrarlos.'
                : 'Los asientos manuales no están disponibles ahora: arriba se dice por qué.';
            formulario.hidden = true;
            $('[data-fp-acciones]').hidden = true;
            return;
        }
        const soloLectura = modo === 'ver';
        if (!conservar) llenarFormulario(expediente ? A.valoresDe(expediente) : {tipo: 'manual', fecha: A.hoy()}, soloLectura);
        formulario.hidden = false;
        formulario.setAttribute('data-modo', modo);
        $('[data-fp-editar-lineas]').hidden = soloLectura;
        $('[data-fp-ayuda-cuentas]').hidden = soloLectura;
        $('#fpBorradorTitulo').textContent = soloLectura ? 'Líneas y datos del asiento' : 'Datos del asiento';
        $('[data-fp-botones]').hidden = !botones.guardar && !botones.descartar;
        $('[data-fp-guardar]').hidden = !botones.guardar;
        $('[data-fp-confirmar]').hidden = !botones.confirmar;
        $('[data-fp-abrir-descarte]').hidden = !botones.descartar;
        if (!botones.descartar) descarte.hidden = true;
        $('[data-fp-acciones]').hidden = !botones.reversar;
        if (!botones.reversar) reverso.hidden = true;
    }

    // ---------------------------------------------------------------- respuestas que no son un éxito

    function avisarConBoton(texto, tipo, etiqueta, accion) {
        const caja = fp.avisar(texto, tipo);
        if (caja && etiqueta) {
            caja.appendChild(n('button', {type: 'button', class: 'btn btn-outline-secondary d-block mt-2', 'data-fp-ver-guardado': true,
                text: etiqueta, onclick: accion}));
        }
        return caja;
    }

    /* Lo que no fue un éxito al guardar, confirmar o descartar (FpAsientos.queHacerCon). `donde`: el formulario cuyos
       campos reciben los errores. Lo escrito no se pierde salvo que la persona lo pida («Ver cómo quedó»). */
    async function atender(r, donde) {
        const q = A.queHacerCon(r);
        if (q.accion === 'abrir') {
            // Este formulario ya se guardó como ese borrador (la respuesta se perdió y se volvió a enviar con cambios): se
            // abre ese borrador sin recargar; lo escrito sigue aquí y el próximo «Guardar» lo guarda en él.
            expediente = q.expediente;
            ponerEnLaUrl(expediente.id);
            pintarModo(A.modo(funciones, expediente) === 'editar');
            avisarConBoton(r.texto + ' Lo que escribiste sigue en el formulario: «Guardar el borrador» guarda los cambios en ese borrador.',
                'aviso', 'Ver lo que quedó guardado', function () { pintarModo(false); fp.avisar(''); });
            return;
        }
        if (q.accion === 'version') {
            const ahora = q.expediente;
            avisarConBoton(r.texto, 'error', ahora ? 'Ver cómo quedó (se pierde lo que cambiaste aquí)' : null, function () {
                expediente = ahora;
                pintarModo(false);
                fp.avisar('Este es el borrador como quedó (versión ' + ahora.version + ').', 'info');
            });
            return;
        }
        if (q.accion === 'releer') {
            if (q.expediente) expediente = q.expediente;
            else await leerExpediente(expediente && expediente.id);
            pintarModo(false);
            fp.avisar(r.texto, 'aviso');
            return;
        }
        if (q.accion === 'cartera') {
            const caja = fp.avisar(r.texto, 'aviso');
            if (caja) caja.appendChild(n('a', {class: 'd-block mt-2', href: fp.paginaUrl('cartera'), text: 'Ir a la cartera inicial'}));
            return;
        }
        if (q.accion === 'excepciones') {
            fp.avisar(r.texto, 'error', {detalle: q.excepciones.map(function (x) { return x.texto; })});
            return;
        }
        if (q.accion === 'errores') {
            const sueltos = fp.pintarErrores(donde, q.errores);
            fp.avisar(r.texto || 'Revisa los datos marcados.', 'error', {detalle: sueltos});
            return;
        }
        fp.avisarDe(r);
    }

    // ---------------------------------------------------------------- guardar, confirmar, descartar, reversar

    /* Guarda lo escrito: alta (con la clave del formulario) o edición (con la versión que se tiene). `paraConfirmar`: si lo
       escrito ya es lo guardado, no lo envía. Devuelve el expediente guardado o null (lo que falló ya se dijo). */
    async function guardar(paraConfirmar) {
        const filas = leerFilas();
        const revision = A.lineasDelEnvio(filas, indice, f);
        if (Object.keys(revision.errores).length) {
            const sueltos = fp.pintarErrores(formulario, revision.errores);
            fp.avisar('Revisa las líneas marcadas: no se envió nada.', 'error', {detalle: sueltos});
            return null;
        }
        if (paraConfirmar && expediente && A.mismoContenido(valores(), filas, expediente, indice, f)) return expediente;
        const datos = A.datosDelBorrador(valores(), revision.lineas);
        const nuevo = !expediente;
        const antes = expediente ? expediente.version : null;
        const r = nuevo
            ? await fp.enviar(A.ruta('manuales'), datos, {clavero: claveroAlta})
            : await fp.enviar(A.ruta('manual', expediente.id), Object.assign({version: expediente.version}, datos), {metodo: 'PATCH'});
        if (!r.ok) {
            await atender(r, formulario);
            return null;
        }
        expediente = r.datos.asiento;
        ponerEnLaUrl(expediente.id);
        fp.quitarErrores(formulario);
        pintarModo(true);
        pintarAvisos();
        const texto = nuevo
            ? (r.datos.repetido ? 'Este borrador ya estaba guardado (el mismo envío).' : 'Se guardó el borrador (expediente N.º ' + expediente.id + ').')
            : (expediente.version === antes ? 'Sin cambios: el borrador ya estaba así.' : 'Se guardaron los cambios del borrador.');
        if (!paraConfirmar) {
            const cuadra = expediente.totales && expediente.totales.cuadra;
            fp.avisar(texto + (cuadra ? '' : ' Todavía no cuadra: se puede guardar así, pero no confirmar.'), cuadra ? 'exito' : 'aviso');
        }
        return expediente;
    }

    async function confirmar() {
        const guardado = await guardar(true);
        if (!guardado) return;
        if (!guardado.capacidades || !guardado.capacidades.confirmar) {
            fp.avisar('El borrador está guardado, pero todavía no se puede confirmar.', 'error',
                {detalle: (guardado.excepciones || []).map(function (x) { return x.texto; })});
            return;
        }
        const r = await fp.enviar(A.ruta('confirmar', guardado.id), {version: guardado.version}, {clavero: claveroConfirmar});
        if (!r.ok) {
            await atender(r, formulario);
            return;
        }
        expediente = r.datos.asiento;
        await leerHistorial();
        pintarModo(false);
        const caja = fp.avisar('Se confirmó: entró al libro como el asiento N.º ' + expediente.asiento.numero + '.', 'exito');
        if (caja) caja.appendChild(n('a', {class: 'd-block mt-2', href: fp.paginaUrl('asiento', {id: expediente.asiento.id}),
            text: 'Ver el asiento N.º ' + expediente.asiento.numero}));
    }

    async function descartar() {
        const r = await fp.enviar(A.ruta('descartar', expediente.id), {version: expediente.version, motivo: descarte.motivo.value});
        if (!r.ok) {
            await atender(r, descarte);
            return;
        }
        expediente = r.datos.asiento;
        descarte.hidden = true;
        descarte.reset();
        pintarModo(false);
        fp.avisar('Se descartó el borrador: no entra al libro y queda en la lista como descartado.', 'exito');
    }

    async function reversar() {
        const r = await fp.enviar(L.ruta('reversar', expediente.asiento.id),
            L.datosDelReverso({motivo: reverso.motivo.value, fecha: reverso.fecha.value}), {clavero: claveroReverso});
        if (!r.ok) {
            const errores = L.erroresDelReverso(r);
            if (errores) {
                const sueltos = fp.pintarErrores(reverso, errores);
                fp.avisar(r.texto, 'error', {detalle: sueltos});
                return;
            }
            fp.avisarDe(r);
            if (r.codigo === 'no_reversable' || r.codigo === 'ya_reversado') {
                await leerExpediente(expediente.id);
                pintarModo(false);
            }
            return;
        }
        expediente = r.datos.expediente || expediente;
        await leerExpediente(expediente.id);
        reverso.hidden = true;
        reverso.reset();
        fp.quitarErrores(reverso);
        pintarModo(false);
        const caja = fp.avisar('Se registró el reverso N.º ' + r.datos.reverso.numero + '.', 'exito');
        if (caja) caja.appendChild(n('a', {class: 'd-block mt-2', href: fp.paginaUrl('asiento', {id: r.datos.reverso.id}),
            text: 'Ver el reverso N.º ' + r.datos.reverso.numero}));
    }

    // ---------------------------------------------------------------- lecturas

    async function leerExpediente(id) {
        if (!id) return false;
        const r = await fp.leer(A.ruta('expediente', id));
        if (!r.ok) {
            fp.avisarDe(r);
            return false;
        }
        expediente = r.datos.asiento;
        historial = expediente.historial || [];
        return true;
    }

    async function leerHistorial() {
        if (expediente) await leerExpediente(expediente.id);
    }

    async function cargarCuentas() {
        const r = await fp.leer(A.ruta('cuentas'));
        pintarCuentas(r.ok ? r.datos.cuentas || [] : []);
        if (!r.ok) $('[data-fp-ayuda-cuentas]').textContent = 'No puedes ver el plan de cuentas: solo se pueden usar las cuentas que ya tiene el borrador.';
    }

    // ---------------------------------------------------------------- eventos y arranque

    formulario.addEventListener('submit', function (evento) {
        evento.preventDefault();
        fp.ocupado(formulario, function () { return guardar(false); });
    });
    $('[data-fp-confirmar]').addEventListener('click', function () {
        fp.ocupado(formulario, confirmar);
    });
    $('[data-fp-agregar]').addEventListener('click', function () {
        if (cuerpo.querySelectorAll('tr[data-fila]').length >= A.LIMITES.lineas) {
            fp.avisar('Un asiento admite hasta ' + A.LIMITES.lineas + ' líneas.', 'aviso');
            return;
        }
        agregarFila({}, false);
        const ultima = cuerpo.querySelectorAll('input[name="cuenta"]');
        if (ultima.length) ultima[ultima.length - 1].focus();
    });
    cuerpo.addEventListener('input', function () { pintarTotales(); });
    cuerpo.addEventListener('change', function () { pintarAvisos(); });
    $('[data-fp-abrir-descarte]').addEventListener('click', function () {
        descarte.hidden = false;
        this.setAttribute('aria-expanded', 'true');
        descarte.motivo.focus();
    });
    $('[data-fp-cancelar-descarte]').addEventListener('click', function () {
        descarte.hidden = true;
        fp.quitarErrores(descarte);
        $('[data-fp-abrir-descarte]').setAttribute('aria-expanded', 'false');
    });
    descarte.addEventListener('submit', function (evento) {
        evento.preventDefault();
        fp.ocupado(descarte, descartar);
    });
    $('[data-fp-abrir-reverso]').addEventListener('click', function () {
        reverso.hidden = false;
        this.setAttribute('aria-expanded', 'true');
        $('#fpReversoTitulo').focus();
    });
    $('[data-fp-cancelar-reverso]').addEventListener('click', function () {
        reverso.hidden = true;
        fp.quitarErrores(reverso);
        $('[data-fp-abrir-reverso]').setAttribute('aria-expanded', 'false');
    });
    reverso.addEventListener('submit', function (evento) {
        evento.preventDefault();
        fp.ocupado(reverso, reversar);
    });

    (async function arrancar() {
        const id = idDeLaUrl();
        if (id) {
            const bien = await leerExpediente(id);
            if (!bien) {
                $('[data-fp-cargando]').hidden = true;
                return;
            }
        }
        if (A.modo(funciones, expediente) !== 'sin_permiso') await cargarCuentas();
        pintarModo(false);
    }());
}());
