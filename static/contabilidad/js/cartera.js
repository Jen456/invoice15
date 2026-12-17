/* «Cartera inicial» (recorrido contable, paquete U4): los documentos de clientes y proveedores de la apertura confirmada
   (saldo inicial, lo aplicado y el saldo de hoy) con sus cobros, pagos y otros descargos. Pantalla funcional: el diseño lo
   hace Codex después.

   API que consume (bajo /contabilidad/api/; FpCartera.RUTAS): GET apertura/cartera/ · GET apertura/cartera/<aux>/ ·
   POST apertura/cartera/<aux>/aplicaciones/ (JSON o, con archivo, multipart) · POST apertura/cartera/aplicaciones/<id>/
   anular/, contabilizar/ y recontabilizar/ · GET apertura/cartera/aplicaciones/<id>/descargar/ · GET cuentas/ (las
   contrapartidas).

   Lo que hace: las pestañas Clientes y Proveedores, el filtro y la búsqueda, los totales (de toda la cartera del tipo, sin
   los documentos del lado contrario), la marca «Sin respaldo (n)» de cada documento y «Sin respaldo» de cada cobro sin
   archivo ni referencia, el vínculo con la aplicación (se cobra allí) o el vínculo roto, el detalle de un documento con
   todas las aplicaciones de su linaje (también las anuladas), su contabilidad, su asiento y su diario, y registrar,
   anular, contabilizar o recontabilizar. Las respuestas de escritura traen el documento VIGENTE del linaje (tras un ajuste o
   una sustitución, el sucesor): la fila se casa por `auxiliar.id` o por `raiz` (FpCartera.casar).

   Todo lo común sale de window.FpContable (static/contabilidad/js/api.js): empresa en la consulta y en el cuerpo, CSRF,
   archivos, respuestas que no son JSON (413, sesión caducada, CSRF), 409, errores por campo, claves de envío y formato de
   importes y fechas. Aquí no se llama a fetch ni se vuelve a escribir nada de eso. Las acciones se pintan solo si el rol
   (`fp.pagina.funciones.cartera_inicial.acciones`) y el documento o el cobro (`capacidades`) las permiten. */
(function () {
    'use strict';
    const fp = window.FpContable;
    const C = window.FpCartera;
    const raiz = document.getElementById('fpCartera');
    if (!fp || !raiz || !C) return;
    const $ = function (selector, base) { return (base || raiz).querySelector(selector); };
    const $$ = function (selector, base) { return Array.prototype.slice.call((base || raiz).querySelectorAll(selector)); };
    const nodo = fp.nodo, importe = fp.formato.importe, fecha = fp.formato.fecha, fechaHora = fp.formato.fechaHora;
    const funcion = (fp.pagina.funciones || {}).cartera_inicial || {};
    const limites = fp.pagina.limites || {};
    const POR_PAGINA = 100;

    const estado = {
        filtro: {tipo: 'cliente', estado: 'todas', q: '', pagina: 1},
        datos: null,          // GET apertura/cartera/
        documento: null,      // GET apertura/cartera/<aux>/ abierto
        cuentas: null,        // GET cuentas/ (las contrapartidas); [] si el rol no las puede leer
        abierta: null         // `{id, accion}`: la acción abierta en una aplicación
    };
    const claveros = {aplicar: fp.clavero(fp.pagina.clave_sugerida), recontabilizar: fp.clavero()};
    const formAplicar = $('[data-fp-aplicar]'), formFiltro = $('[data-fp-filtro]');

    function vaciar(elemento) {
        while (elemento && elemento.firstChild) elemento.removeChild(elemento.firstChild);
        return elemento;
    }

    function tag(estadoDe, texto, extra) {
        return nodo('span', Object.assign({class: 'fp-work-tag', 'data-state': C.TONO[estadoDe] || null, text: texto}, extra || {}));
    }

    function celda(etiqueta, hijos, extra) {
        return nodo('td', Object.assign({'data-label': etiqueta}, extra || {}), hijos);
    }

    function contar(nombre) {
        raiz.dataset[nombre] = String((Number(raiz.dataset[nombre]) || 0) + 1);
    }

    function enlaceDeFalta(falta) {
        return falta.url ? nodo('a', {href: falta.url, text: falta.texto}) : nodo('span', {text: falta.texto});
    }

    /* Lo que hace la pantalla con una respuesta que no fue un éxito, en el formulario `contenedor` (los errores junto a su
       campo; lo escrito y el archivo elegido se conservan). */
    function fallo(r, contenedor, errores) {
        if (r.tipo === 'validacion' || r.tipo === 'grande') {
            const lista = errores || r.errores;
            const sueltos = contenedor ? fp.pintarErrores(contenedor, lista) : [];
            fp.avisar(r.tipo === 'grande' ? r.texto : (r.texto || 'Revisa los datos marcados.'), 'error', {detalle: sueltos});
            return;
        }
        if (r.tipo === 'datos') {
            const caja = fp.avisar(r.texto, 'error');
            if (caja) caja.appendChild(nodo('ul', {class: 'mb-0 mt-2'}, ((r.datos && r.datos.faltan) || []).map(function (f) {
                return nodo('li', {}, [enlaceDeFalta(f)]);
            })));
            return;
        }
        if (r.tipo === 'reintentar') {
            fp.avisar(r.texto + ' Pulsa otra vez el mismo botón: se repite el mismo envío, sin duplicar nada.', 'aviso');
            return;
        }
        if (r.codigo === 'auxiliar_vinculado' && r.datos && r.datos.vinculo) {
            const caja = fp.avisar(r.texto, 'aviso');
            if (caja && r.datos.vinculo.url) caja.appendChild(nodo('a', {class: 'd-block mt-2', href: r.datos.vinculo.url, text: 'Ir a donde se registra'}));
            releer();
            return;
        }
        if (r.tipo === 'estado' || r.tipo === 'conflicto' || r.tipo === 'version') {
            fp.avisar(r.texto + ' Se vuelve a leer el documento.', 'aviso');
            releer();
            return;
        }
        fp.avisarDe(r);
    }

    // ---------------------------------------------------------------- la URL

    function leerUrl() {
        try {
            const q = new URLSearchParams(window.location.search);
            const tipo = q.get('tipo');
            estado.filtro = {tipo: tipo === 'proveedor' ? 'proveedor' : 'cliente',
                estado: ['todas', 'pendiente', 'saldada'].indexOf(q.get('estado')) !== -1 ? q.get('estado') : 'todas',
                q: q.get('q') || '', pagina: Math.max(1, parseInt(q.get('pagina'), 10) || 1)};
            const documento = parseInt(q.get('documento'), 10);
            return documento > 0 ? documento : null;
        } catch (_) {
            return null;
        }
    }

    function escribirUrl() {
        try {
            const q = new URLSearchParams();
            const f = estado.filtro;
            if (f.tipo !== 'cliente') q.set('tipo', f.tipo);
            if (f.estado !== 'todas') q.set('estado', f.estado);
            if (f.q) q.set('q', f.q);
            if (f.pagina > 1) q.set('pagina', String(f.pagina));
            if (estado.documento) q.set('documento', String(estado.documento.auxiliar.id));
            const consulta = q.toString();
            window.history.replaceState(null, '', window.location.pathname + (consulta ? '?' + consulta : ''));
        } catch (_) { /* sin historial: no importa */ }
    }

    // ---------------------------------------------------------------- la lista

    async function leerLista() {
        const f = estado.filtro;
        const r = await fp.leer(C.ruta('cartera'), {tipo: f.tipo, estado: f.estado, q: f.q, pagina: f.pagina, por_pagina: POR_PAGINA});
        $('[data-fp-cargando]').hidden = true;
        if (!r.ok) {
            fallo(r);
            contar('fpLecturas');
            return false;
        }
        estado.datos = r.datos;
        pintarLista();
        contar('fpLecturas');
        return true;
    }

    function pintarSinApertura() {
        const caja = vaciar($('[data-fp-sin-apertura]'));
        const sin = estado.datos && !estado.datos.corte;
        caja.hidden = !sin;
        $('[data-fp-lista]').hidden = !!sin || !estado.datos || !!estado.documento;
        if (!sin) return;
        caja.appendChild(nodo('p', {class: 'mb-1', text: 'La cartera inicial sale de la apertura confirmada: todavía no hay ninguna.'}));
        const faltan = (funcion.faltan || []);
        caja.appendChild(faltan.length ? nodo('ul', {class: 'mb-0'}, faltan.map(function (f) { return nodo('li', {}, [enlaceDeFalta(f)]); }))
            : nodo('a', {href: fp.paginaUrl('apertura'), text: 'Ir a la apertura contable'}));
    }

    function pintarAvisos() {
        const caja = vaciar($('[data-fp-avisos]'));
        (funcion.avisos || []).forEach(function (a) {
            caja.appendChild(nodo('p', {class: 'alert alert-warning ca-aviso', 'data-aviso': a.codigo}, [nodo('span', {text: a.texto
                + (a.cantidad !== undefined && a.cantidad !== null ? ' (' + a.cantidad + ')' : '')})]));
        });
    }

    function pintarLista() {
        pintarSinApertura();
        const d = estado.datos;
        if (!d || !d.corte) return;
        $('[data-fp-corte]').textContent = 'Apertura al ' + fecha(d.corte);
        $$('[data-fp-pestanas] [data-tipo]').forEach(function (b) { b.setAttribute('aria-pressed', b.dataset.tipo === estado.filtro.tipo ? 'true' : 'false'); });
        formFiltro.elements.estado.value = estado.filtro.estado;
        formFiltro.elements.q.value = estado.filtro.q;
        const t = d.totales || {};
        const totales = vaciar($('[data-fp-totales]'));
        [['Documentos', String(t.documentos === undefined ? '—' : t.documentos)], ['Saldo inicial', importe(t.saldo_inicial)],
            ['Aplicado', importe(t.aplicado)], ['Saldo de hoy', importe(t.saldo)], ['Saldo de la cuenta sin detalle', importe(t.sin_detalle)]]
            .forEach(function (par, i) {
                totales.appendChild(nodo('div', {class: 'ca-dato'}, [nodo('dt', {text: par[0]}),
                    nodo('dd', {class: 'fp-work-money', 'data-total': ['documentos', 'saldo_inicial', 'aplicado', 'saldo', 'sin_detalle'][i], text: par[1]})]));
            });
        pintarAvisos();
        const cuerpo = vaciar($('[data-fp-documentos]'));
        (d.cartera || []).forEach(function (fila) { cuerpo.appendChild(filaDelDocumento(fila)); });
        if (!(d.cartera || []).length) {
            cuerpo.appendChild(nodo('tr', {}, [nodo('td', {colspan: '7', text: estado.filtro.q || estado.filtro.estado !== 'todas'
                ? 'Ningún documento con ese filtro.' : 'La apertura no tiene documentos de ' + (estado.filtro.tipo === 'cliente' ? 'clientes' : 'proveedores') + ' en su detalle.'})]));
        }
        paginador(d.paginacion);
    }

    function paginador(p) {
        const caja = vaciar($('[data-fp-paginas]'));
        if (!p || p.paginas <= 1) return;
        caja.appendChild(nodo('span', {text: 'Página ' + p.pagina + ' de ' + p.paginas + ' (' + p.total + ')'}));
        [['Anterior', p.pagina - 1, p.pagina <= 1], ['Siguiente', p.pagina + 1, p.pagina >= p.paginas]].forEach(function (b) {
            caja.appendChild(nodo('button', {type: 'button', class: 'btn btn-outline-secondary btn-sm', id: 'caPagina' + b[0], text: b[0], disabled: b[2],
                onclick: function () { estado.filtro.pagina = b[1]; escribirUrl(); leerLista(); }}));
        });
    }

    function descripcionDelDocumento(fila) {
        const doc = fila.documento || {};
        return [doc.numero ? 'N.º ' + doc.numero : 'Sin número', doc.fecha ? 'del ' + fecha(doc.fecha) : '',
            doc.vencimiento ? 'vence el ' + fecha(doc.vencimiento) : ''].filter(Boolean).join(' · ');
    }

    function filaDelDocumento(fila) {
        const acciones = C.accionesDeLaFila(funcion, fila);
        const enEstado = [Number(fila.saldo) > 0 ? tag('con_saldo', 'Con saldo') : tag('saldado', 'Saldado')];
        const marca = C.marcaDeLaFila(fila);
        if (marca) enEstado.push(' ', tag('sin_respaldo', marca, {'data-fp-sin-respaldo': String(fila.aplicaciones_sin_respaldo)}));
        const vinculo = C.textoDeVinculo(fila.vinculo, fp.paginaUrl('apertura', {}, {paso: 'auxiliares'}));
        if (vinculo) enEstado.push(nodo('small', {'data-fp-vinculo': fila.vinculo.tipo}, [vinculo.url ? nodo('a', {href: vinculo.url, text: vinculo.texto}) : vinculo.texto]));
        const natural = C.DE_LA_NATURALEZA[fila.naturaleza] || {};
        const botones = [
            acciones.cobrar ? nodo('button', {type: 'button', class: 'btn btn-primary btn-sm', 'data-fp-aplicar-en': String(fila.id), 'data-tipo-aplicacion': natural.tipo,
                text: natural.accion}) : null,
            acciones.descargar ? nodo('button', {type: 'button', class: 'btn btn-outline-secondary btn-sm', 'data-fp-aplicar-en': String(fila.id),
                'data-tipo-aplicacion': 'otro_descargo', text: 'Otro descargo'}) : null,
            nodo('button', {type: 'button', class: 'btn btn-outline-secondary btn-sm', 'data-fp-ver': String(fila.id), text: 'Ver el detalle'})];
        return nodo('tr', {'data-documento': String(fila.id), 'data-raiz': String(fila.raiz)}, [
            celda('Tercero', [nodo('span', {text: fila.tercero ? fila.tercero.nombre : '—'}), nodo('small', {text: fila.tercero ? fila.tercero.identificacion : ''})]),
            celda('Documento', [nodo('span', {text: descripcionDelDocumento(fila)}), nodo('small', {text: fila.linea && fila.linea.cuenta
                ? fila.linea.cuenta.codigo + ' · ' + fila.linea.cuenta.nombre : ''})]),
            celda('Saldo inicial', [nodo('span', {class: 'fp-work-money', 'data-campo': 'saldo_inicial', text: importe(fila.saldo_inicial)})]),
            celda('Aplicado', [nodo('span', {class: 'fp-work-money', 'data-campo': 'aplicado', text: importe(fila.aplicado)})]),
            celda('Saldo', [nodo('span', {class: 'fp-work-money', 'data-campo': 'saldo', text: importe(fila.saldo)})]),
            celda('Estado', enEstado),
            celda('Qué hacer', [nodo('div', {class: 'ca-botones'}, botones)])
        ]);
    }

    $$('[data-fp-pestanas] [data-tipo]').forEach(function (boton) {
        boton.addEventListener('click', function () {
            if (estado.filtro.tipo === boton.dataset.tipo) return;
            estado.filtro = {tipo: boton.dataset.tipo, estado: estado.filtro.estado, q: '', pagina: 1};
            cerrarDetalle(false);
            escribirUrl();
            leerLista();
        });
    });
    formFiltro.addEventListener('submit', function (evento) {
        evento.preventDefault();
        estado.filtro = {tipo: estado.filtro.tipo, estado: formFiltro.elements.estado.value, q: C.limpio(formFiltro.elements.q.value), pagina: 1};
        escribirUrl();
        fp.ocupado(formFiltro, leerLista);
    });

    // ---------------------------------------------------------------- el detalle

    async function abrirDetalle(id, opciones) {
        const o = opciones || {};
        const r = await fp.leer(C.ruta('documento', id));
        if (!r.ok) {
            fallo(r);
            return false;
        }
        estado.documento = r.datos;
        estado.abierta = null;
        // Casar la fila de la lista con el documento vigente (pudo pedirse por un id anterior del linaje).
        const filas = (estado.datos && estado.datos.cartera) || [];
        const i = C.casar(filas, {auxiliar: r.datos.auxiliar});
        if (i !== -1) filas[i] = r.datos.auxiliar;
        pintarDetalle();
        if (o.aplicar) abrirAplicar(o.aplicar);
        escribirUrl();
        if (!o.sinFoco) {
            const titulo = $('[data-fp-detalle-titulo]');
            titulo.setAttribute('tabindex', '-1');
            titulo.focus();
        }
        contar('fpDetalles');
        return true;
    }

    function cerrarDetalle(conUrl) {
        estado.documento = null;
        formAplicar.hidden = true;
        $('[data-fp-detalle]').hidden = true;
        $('[data-fp-lista]').hidden = !estado.datos || !estado.datos.corte;
        if (conUrl !== false) escribirUrl();
    }

    async function releer() {
        await leerLista();
        if (estado.documento) await abrirDetalle(estado.documento.auxiliar.id, {sinFoco: true});
    }

    function pintarDetalle() {
        const d = estado.documento;
        const seccion = $('[data-fp-detalle]');
        seccion.hidden = !d;
        $('[data-fp-lista]').hidden = !!d;
        if (!d) return;
        const a = d.auxiliar;
        $('[data-fp-detalle-titulo]').textContent = (a.tercero ? a.tercero.nombre : '—') + ' · ' + descripcionDelDocumento(a);
        const datos = vaciar($('[data-fp-detalle-datos]'));
        [['Cartera', C.texto(C.NATURALEZAS, a.naturaleza)], ['Identificación', a.tercero ? a.tercero.identificacion : '—'],
            ['Cuenta', a.linea && a.linea.cuenta ? a.linea.cuenta.codigo + ' · ' + a.linea.cuenta.nombre : '—'],
            ['Saldo inicial al ' + fecha(d.corte), importe(a.saldo_inicial)], ['Aplicado', importe(a.aplicado)], ['Saldo de hoy', importe(a.saldo)]]
            .forEach(function (par, i) {
                datos.appendChild(nodo('div', {class: 'ca-dato'}, [nodo('dt', {text: par[0]}),
                    nodo('dd', {'data-dato': ['naturaleza', 'identificacion', 'cuenta', 'saldo_inicial', 'aplicado', 'saldo'][i], text: par[1]})]));
            });
        const vinculo = vaciar($('[data-fp-detalle-vinculo]'));
        const v = C.textoDeVinculo(a.vinculo, fp.paginaUrl('apertura', {}, {paso: 'auxiliares'}));
        if (v) vinculo.appendChild(nodo('p', {class: 'alert alert-info'}, [v.url ? nodo('a', {href: v.url, text: v.texto}) : v.texto]));
        if (C.marcaDeLaFila(a)) vinculo.appendChild(nodo('p', {class: 'alert alert-warning'}, [tag('sin_respaldo', C.marcaDeLaFila(a)),
            ' ', nodo('span', {text: 'Cobros, pagos o descargos vigentes sin archivo ni referencia.'})]));
        const botones = vaciar($('[data-fp-detalle-botones]'));
        const acciones = C.accionesDeLaFila(funcion, a);
        const natural = C.DE_LA_NATURALEZA[a.naturaleza] || {};
        if (acciones.cobrar) botones.appendChild(nodo('button', {type: 'button', class: 'btn btn-primary', 'data-fp-abrir-aplicar': natural.tipo, text: natural.accion}));
        if (acciones.descargar) botones.appendChild(nodo('button', {type: 'button', class: 'btn btn-outline-secondary', 'data-fp-abrir-aplicar': 'otro_descargo', text: 'Otro descargo'}));
        if (!acciones.cobrar && C.acciones(funcion).cobrar && !v && Number(a.saldo) <= 0) {
            botones.appendChild(nodo('p', {class: 'ca-nota', text: 'El documento ya no tiene saldo.'}));
        }
        if (!formAplicar.hidden && !acciones.cobrar && !acciones.descargar) formAplicar.hidden = true;
        pintarAplicaciones();
    }

    function pintarAplicaciones() {
        const d = estado.documento;
        const cuerpo = vaciar($('[data-fp-aplicaciones]'));
        const aplicaciones = (d && d.aplicaciones) || [];
        if (!aplicaciones.length) cuerpo.appendChild(nodo('tr', {}, [nodo('td', {colspan: '7', text: 'Todavía no hay cobros, pagos ni descargos sobre este documento.'})]));
        aplicaciones.forEach(function (ap) {
            cuerpo.appendChild(filaDeLaAplicacion(ap));
            if (estado.abierta && estado.abierta.id === ap.id) cuerpo.appendChild(filaDeLaAccion(ap, estado.abierta.accion));
        });
    }

    function filaDeLaAplicacion(ap) {
        const c = C.contabilidadDe(ap);
        const contabilidad = [tag(c.estado, c.texto)];
        if (ap.contabilidad && ap.contabilidad.asiento) {
            contabilidad.push(nodo('small', {}, [nodo('a', {href: fp.paginaUrl('asiento', {id: ap.contabilidad.asiento.id}), text: 'Asiento ' + ap.contabilidad.asiento.numero})]));
        }
        if (ap.contabilidad && ap.contabilidad.reverso) {
            contabilidad.push(nodo('small', {}, [nodo('a', {href: fp.paginaUrl('asiento', {id: ap.contabilidad.reverso.id}), text: 'Reverso ' + ap.contabilidad.reverso.numero})]));
        }
        if (ap.contabilidad && (ap.contabilidad.asiento || ap.contabilidad.reverso)) {
            contabilidad.push(nodo('small', {}, [nodo('a', {href: fp.paginaUrl('diario', {}, C.consultaDelDiario(ap)), text: 'Ver en el diario'})]));
        }
        c.excepciones.forEach(function (t) { contabilidad.push(nodo('small', {class: 'ca-excepcion', text: t})); });
        const respaldo = [];
        if (ap.archivo && ap.archivo.recurso) {
            respaldo.push(nodo('a', {href: fp.url(ap.archivo.recurso.api), 'data-fp-download': '', text: ap.archivo.nombre}));
            respaldo.push(nodo('small', {text: fp.formato.tamano(ap.archivo.tamano) + ' · huella ' + String(ap.archivo.sha256 || '').slice(0, 12)}));
        }
        if (ap.referencia) respaldo.push(nodo('small', {text: 'Referencia: ' + ap.referencia}));
        if (C.sinRespaldo(ap)) respaldo.push(tag('sin_respaldo', 'Sin respaldo', {'data-fp-sin-respaldo': ''}));
        const enEstado = [tag(ap.estado, ap.estado === 'vigente' ? 'Vigente' : 'Anulado')];
        if (ap.estado !== 'vigente') enEstado.push(nodo('small', {text: 'Anulado por ' + (ap.anulado_por || '—') + ' el ' + fechaHora(ap.anulado_en)
            + (ap.motivo_anulacion ? ': ' + ap.motivo_anulacion : '')}));
        enEstado.push(nodo('small', {text: 'Registrado por ' + (ap.registrado_por || '—') + ' el ' + fechaHora(ap.registrado_en)}));
        (ap.avisos || []).forEach(function (a) { enEstado.push(nodo('small', {class: 'ca-aviso-fila', 'data-aviso': a.codigo, text: a.texto})); });
        const acciones = C.accionesDeLaAplicacion(funcion, ap);
        const botones = [['anular', 'Anular'], ['contabilizar', 'Contabilizar'], ['recontabilizar', 'Recontabilizar']].filter(function (b) { return acciones[b[0]]; })
            .map(function (b) {
                return nodo('button', {type: 'button', class: 'btn btn-outline-secondary btn-sm', 'data-fp-accion': b[0], 'data-aplicacion': String(ap.id),
                    'aria-expanded': estado.abierta && estado.abierta.id === ap.id && estado.abierta.accion === b[0] ? 'true' : 'false', text: b[1]});
            });
        return nodo('tr', {'data-aplicacion': String(ap.id), 'data-estado': ap.estado}, [
            celda('Fecha', [fecha(ap.fecha)]),
            celda('Qué', [nodo('span', {text: C.queEs(ap)}), ap.nota ? nodo('small', {text: ap.nota}) : null,
                ap.cuenta_contrapartida ? nodo('small', {text: 'Contrapartida: ' + ap.cuenta_contrapartida.codigo + ' · ' + ap.cuenta_contrapartida.nombre}) : null]),
            celda('Importe', [nodo('span', {class: 'fp-work-money', text: importe(ap.importe)})]),
            celda('Respaldo', respaldo.length ? respaldo : ['—']),
            celda('Contabilidad', contabilidad),
            celda('Estado', enEstado),
            celda('Qué hacer', botones.length ? [nodo('div', {class: 'ca-botones'}, botones)] : ['—'])
        ]);
    }

    // ------------------------------------------- anular, contabilizar y recontabilizar

    function entradaDe(nombre, etiqueta, id, atributos) {
        return nodo('div', {class: 'form-group'}, [nodo('label', {for: id, text: etiqueta}),
            nodo('input', Object.assign({type: 'text', class: 'form-control form-control-sm', id: id, name: nombre}, atributos || {}))]);
    }

    function selectDeCuentas(id, tipo, elegida) {
        const select = nodo('select', {class: 'form-control form-control-sm', id: id, name: 'cuenta_contrapartida_id'});
        llenarCuentas(select, tipo, elegida);
        return nodo('div', {class: 'form-group'}, [nodo('label', {for: id, text: 'Cuenta de contrapartida'}), select]);
    }

    function filaDeLaAccion(ap, accion) {
        const id = 'ca' + accion + ap.id;
        const form = nodo('form', {class: 'ca-accion', novalidate: true, 'data-fp-form': accion, 'data-aplicacion': String(ap.id)});
        if (accion === 'anular') {
            form.appendChild(entradaDe('motivo', 'Motivo para anular', id + 'Motivo', {maxlength: String(C.MOTIVO_MAX)}));
            form.appendChild(entradaDe('fecha', 'Fecha del reverso (solo si el período del asiento está cerrado)', id + 'Fecha', {type: 'date'}));
            form.appendChild(nodo('p', {class: 'ca-nota', text: 'Anular devuelve el saldo al documento y reversa su asiento; nada se borra.'}));
        } else if (accion === 'contabilizar') {
            form.appendChild(selectDeCuentas(id + 'Cuenta', ap.tipo, ap.cuenta_contrapartida && ap.cuenta_contrapartida.id));
            form.appendChild(entradaDe('fecha', 'Fecha del asiento (solo si el período está cerrado)', id + 'Fecha', {type: 'date'}));
        } else {
            form.appendChild(entradaDe('motivo', 'Motivo para recontabilizar', id + 'Motivo', {maxlength: String(C.MOTIVO_MAX)}));
            form.appendChild(entradaDe('fecha', 'Fecha (opcional)', id + 'Fecha', {type: 'date'}));
            form.appendChild(nodo('p', {class: 'ca-nota', text: 'La apertura movió este documento a otra cuenta: se reversa el asiento y se hace otro con la cuenta de hoy.'}));
        }
        form.appendChild(nodo('div', {class: 'fp-work-actions'}, [nodo('button', {type: 'submit', class: 'btn btn-primary btn-sm',
            text: accion === 'anular' ? 'Anular' : (accion === 'contabilizar' ? 'Contabilizar' : 'Recontabilizar')}),
            nodo('button', {type: 'button', class: 'btn btn-outline-secondary btn-sm', 'data-fp-cerrar-accion': '', text: 'Cancelar'})]));
        return nodo('tr', {class: 'ca-accion-fila'}, [nodo('td', {colspan: '7'}, [form])]);
    }

    async function enviarAccion(form) {
        const accion = form.dataset.fpForm, id = Number(form.dataset.aplicacion);
        const campos = form.elements;
        fp.quitarErrores(form);
        let r;
        if (accion === 'anular') {
            r = await fp.enviar(C.ruta('anular', id), C.cuerpoDeAnular({motivo: campos.motivo.value, fecha: campos.fecha.value}));
        } else if (accion === 'contabilizar') {
            r = await fp.enviar(C.ruta('contabilizar', id), C.cuerpoDeContabilizar({cuenta_contrapartida_id: campos.cuenta_contrapartida_id.value,
                fecha: campos.fecha.value}));
        } else {
            r = await fp.enviar(C.ruta('recontabilizar', id), C.cuerpoDeRecontabilizar({motivo: campos.motivo.value, fecha: campos.fecha.value}),
                {clavero: claveros.recontabilizar});
            if (!r.ok && r.codigo === 'clave_usada') claveros.recontabilizar.renovar();
        }
        if (!r.ok) {
            fallo(r, form);
            return;
        }
        const ap = r.datos.aplicacion || {};
        const c = C.contabilidadDe(ap);
        let texto;
        if (accion === 'anular') {
            texto = 'Anulado: el documento vuelve a tener ' + importe(r.datos.auxiliar && r.datos.auxiliar.saldo) + ' de saldo'
                + (ap.contabilidad && ap.contabilidad.reverso ? '; su asiento se reversó (' + ap.contabilidad.reverso.numero + ').' : '.')
                + (ap.contabilidad && ap.contabilidad.anulacion_pendiente ? ' El reverso quedó pendiente (período cerrado): contabilízalo con la fecha que corresponda.' : '');
        } else if (accion === 'contabilizar') {
            texto = c.estado === 'confirmado' && ap.contabilidad.asiento ? 'Contabilizado: asiento ' + ap.contabilidad.asiento.numero + '.' : c.texto + '.';
        } else {
            texto = r.datos.repetido ? 'Ya estaba recontabilizado con este mismo envío.' : 'Recontabilizado con la cuenta de hoy.';
        }
        estado.abierta = null;
        fp.avisar(texto, 'exito');
        aplicarRespuesta(r.datos);
        await abrirDetalle(r.datos.auxiliar ? r.datos.auxiliar.id : estado.documento.auxiliar.id, {sinFoco: true});
    }

    /* La fila y los totales de la lista con lo que devolvió una escritura (el documento vigente del linaje). */
    function aplicarRespuesta(datos) {
        if (!estado.datos) return;
        const filas = estado.datos.cartera || [];
        const i = C.casar(filas, datos);
        if (i !== -1) filas[i] = C.filaActualizada(filas[i], datos.auxiliar);
        estado.datos.totales = C.totalesActualizados(estado.datos.totales, datos.cartera, estado.filtro.tipo);
        pintarLista();
    }

    // ------------------------------------------- registrar un cobro, un pago o un descargo

    async function cuentas() {
        if (estado.cuentas) return estado.cuentas;
        const r = await fp.leer(C.ruta('cuentas'));
        estado.cuentas = r.ok ? (r.datos.cuentas || []) : [];
        estado.cuentasLeidas = r.ok;
        return estado.cuentas;
    }

    function llenarCuentas(select, tipo, elegida) {
        vaciar(select);
        const documento = estado.documento && estado.documento.auxiliar;
        const lista = C.contrapartidas(estado.cuentas, tipo, documento && documento.linea && documento.linea.cuenta ? documento.linea.cuenta.id : null);
        select.appendChild(nodo('option', {value: '', text: lista.length ? 'Elige la cuenta (caja, bancos…)' : 'Sin cuenta: queda sin contabilizar'}));
        lista.forEach(function (c) { select.appendChild(nodo('option', {value: String(c.id), text: c.codigo + ' · ' + c.nombre})); });
        if (elegida) select.value = String(elegida);
    }

    function tipoElegido() {
        const marcado = $('input[name="tipo"]:checked', formAplicar);
        return marcado ? marcado.value : '';
    }

    function alCambiarAplicar() {
        const descargo = tipoElegido() === 'otro_descargo';
        $$('[data-solo-descargo]', formAplicar).forEach(function (n) { n.hidden = !descargo; });
        $$('[data-solo-tesoreria]', formAplicar).forEach(function (n) { n.hidden = descargo; });
        const select = formAplicar.elements.cuenta_contrapartida_id;
        const elegida = select.value;
        llenarCuentas(select, tipoElegido(), elegida);
        $('[data-fp-contrapartida-nota]', formAplicar).textContent = estado.cuentasLeidas === false
            ? 'Tu perfil no puede leer el plan de cuentas: se registra sin contabilizar y se contabiliza después.'
            : (descargo ? 'En un descargo, la cuenta que corresponda (retenciones, devoluciones, gasto…).' : 'Caja o bancos: por donde entró o salió el dinero.');
        const archivo = formAplicar.elements.archivo.files[0];
        const aviso = C.avisoDeRespaldo({tipo: tipoElegido(), referencia: formAplicar.elements.referencia.value}, archivo);
        const caja = $('[data-fp-sin-respaldo]', formAplicar);
        caja.hidden = !aviso;
        caja.textContent = aviso || '';
    }

    async function abrirAplicar(tipo) {
        const a = estado.documento && estado.documento.auxiliar;
        if (!a) return;
        const natural = C.DE_LA_NATURALEZA[a.naturaleza] || {};
        fp.quitarErrores(formAplicar);
        formAplicar.hidden = false;
        const radio = $('[data-fp-tipo-natural]', formAplicar);
        radio.value = natural.tipo;
        $('[data-fp-tipo-texto]', formAplicar).textContent = natural.registrado || '';
        $$('input[name="tipo"]', formAplicar).forEach(function (r) { r.checked = r.value === (tipo || natural.tipo); });
        const subtipo = vaciar(formAplicar.elements.subtipo);
        subtipo.appendChild(nodo('option', {value: '', text: 'Elige qué descarga el saldo'}));
        C.subtiposDe(a.naturaleza).forEach(function (s) { subtipo.appendChild(nodo('option', {value: s[0], text: s[1]})); });
        $('[data-fp-aplicar-titulo]', formAplicar).textContent = (tipo === 'otro_descargo' ? 'Otro descargo' : natural.accion) + ' sobre el saldo de '
            + importe(a.saldo);
        $('[data-fp-aplicar-boton]', formAplicar).textContent = 'Registrar';
        $('[data-fp-limite="respaldo-cobro"]', formAplicar).textContent = C.LIMITE_RESPALDO.texto + ' Sin archivo ni referencia se guarda igual, marcado «Sin respaldo».';
        await cuentas();
        alCambiarAplicar();
        formAplicar.elements.fecha.focus();
    }

    formAplicar.addEventListener('change', function (evento) {
        if (evento.target.name === 'archivo') claveros.aplicar.renovar();
        alCambiarAplicar();
    });
    formAplicar.elements.referencia.addEventListener('input', alCambiarAplicar);
    $('[data-fp-cerrar-aplicar]').addEventListener('click', function () {
        formAplicar.hidden = true;
        fp.quitarErrores(formAplicar);
    });

    formAplicar.addEventListener('submit', function (evento) {
        evento.preventDefault();
        fp.ocupado(formAplicar, async function () {
            fp.quitarErrores(formAplicar);
            const a = estado.documento.auxiliar;
            const campos = formAplicar.elements;
            const archivo = campos.archivo.files[0] || null;
            const problema = C.revisarArchivo(archivo, limites.peticion);
            if (problema) {
                fp.pintarErrores(formAplicar, {archivo: [problema]});
                fp.avisar('No se envió: ' + problema, 'error');
                return;
            }
            const cuerpo = C.cuerpoDeAplicacion(a.naturaleza, {tipo: tipoElegido(), subtipo: campos.subtipo.value, fecha: campos.fecha.value,
                importe: campos.importe.value, medio: campos.medio.value, referencia: campos.referencia.value, nota: campos.nota.value,
                cuenta_contrapartida_id: campos.cuenta_contrapartida_id.value});
            const ruta = C.ruta('aplicaciones', a.id);
            const r = archivo ? await fp.subir(ruta, Object.assign({}, cuerpo, {archivo: archivo}), {clavero: claveros.aplicar})
                : await fp.enviar(ruta, cuerpo, {clavero: claveros.aplicar});
            if (r.ok) {
                const datos = r.datos;
                formAplicar.reset();
                formAplicar.hidden = true;
                fp.avisar(C.textoDelRegistro(datos, a.naturaleza, importe), datos.aplicacion && C.sinRespaldo(datos.aplicacion) ? 'aviso' : 'exito',
                    {detalle: ((datos.aplicacion && datos.aplicacion.avisos) || []).map(function (x) { return x.texto; })});
                aplicarRespuesta(datos);
                await abrirDetalle(datos.auxiliar ? datos.auxiliar.id : a.id, {sinFoco: true});
                return;
            }
            if (r.codigo === 'clave_usada') claveros.aplicar.renovar();
            fallo(r, formAplicar, C.erroresDeAplicacion(r));
        });
    });

    // ---------------------------------------------------------------- clics

    raiz.addEventListener('click', function (evento) {
        const ver = evento.target.closest('[data-fp-ver]');
        if (ver) {
            formAplicar.hidden = true;
            abrirDetalle(Number(ver.dataset.fpVer));
            return;
        }
        const aplicarEn = evento.target.closest('[data-fp-aplicar-en]');
        if (aplicarEn) {
            abrirDetalle(Number(aplicarEn.dataset.fpAplicarEn), {aplicar: aplicarEn.dataset.tipoAplicacion});
            return;
        }
        const abrir = evento.target.closest('[data-fp-abrir-aplicar]');
        if (abrir) {
            abrirAplicar(abrir.dataset.fpAbrirAplicar);
            return;
        }
        if (evento.target.closest('[data-fp-cerrar-detalle]')) {
            cerrarDetalle();
            const fila = $('[data-fp-documentos] tr[data-documento] [data-fp-ver]');
            if (fila) fila.focus();
            return;
        }
        const accion = evento.target.closest('[data-fp-accion]');
        if (accion) {
            const id = Number(accion.dataset.aplicacion);
            const misma = estado.abierta && estado.abierta.id === id && estado.abierta.accion === accion.dataset.fpAccion;
            estado.abierta = misma ? null : {id: id, accion: accion.dataset.fpAccion};
            const preparar = estado.abierta && estado.abierta.accion === 'contabilizar' ? cuentas() : Promise.resolve();
            preparar.then(function () {
                pintarAplicaciones();
                const form = $('[data-fp-form]');
                const primero = form ? $('input, select', form) : null;
                if (primero) primero.focus();
            });
            return;
        }
        if (evento.target.closest('[data-fp-cerrar-accion]')) {
            estado.abierta = null;
            pintarAplicaciones();
        }
    });

    raiz.addEventListener('submit', function (evento) {
        const form = evento.target.closest('[data-fp-form]');
        if (!form) return;
        evento.preventDefault();
        fp.ocupado(form, function () { return enviarAccion(form); });
    });

    // ---------------------------------------------------------------- arranque

    C.ESTADOS_LISTA.forEach(function (p) { formFiltro.elements.estado.appendChild(nodo('option', {value: p[0], text: p[1]})); });
    C.MEDIOS.forEach(function (p) { formAplicar.elements.medio.appendChild(nodo('option', {value: p[0], text: p[1]})); });
    formAplicar.elements.medio.insertBefore(nodo('option', {value: '', text: 'Elige el medio'}), formAplicar.elements.medio.firstChild);
    formAplicar.elements.medio.value = '';
    (async function () {
        const documento = leerUrl();
        const leida = await leerLista();
        if (leida && documento && estado.datos && estado.datos.corte) await abrirDetalle(documento, {sinFoco: true});
    }());
}());
