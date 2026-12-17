/* Cliente común de las pantallas del recorrido contable (/contabilidad/…): lo usa cada página por `window.FpContable`.
   Ninguna pantalla vuelve a escribir nada de esto.

   - Toda petición lleva la empresa de la pestaña en la consulta (`?empresa=<id>`: es lo único que mira el plan) y, en los
     envíos, repetida en el cuerpo (`"empresa"` del JSON o campo `empresa` del formulario).
   - Envíos: JSON (`enviar`; un PATCH va siempre en JSON) o `FormData` para archivos (`subir`), con `X-CSRFToken` leído
     de la cookie al enviar (no al cargar la página).
   - Toda respuesta vuelve con la misma forma, también las que no son JSON (el 413 de nginx, el 403 de CSRF, el 400 de
     un formulario que Django no pudo leer, la redirección al inicio de sesión, un 502): nunca se lanza una excepción ni
     se pierde lo escrito. `tipo` dice qué hacer; `recargar`, que hace falta volver a cargar la página; `reintentar`, que
     se puede repetir el mismo envío con la misma clave.
   - `clave`: una por formulario (`clavero`), la misma en cada reintento y nueva después de un éxito.
   - Errores por campo (`errores`), también por fila (`lineas.2.debe`, `filas.7.codigo`).
   - Formato de importes (texto con dos decimales; `null` es «pendiente», nunca cero) y de fechas, sin pasar por números
     de coma flotante ni por la zona horaria del navegador.

   Sin dependencias. En el navegador deja `window.FpContable`; con Node (tests/frontend/api.test.cjs) exporta la fábrica. */
(function (global, fabrica) {
    'use strict';
    const modulo = fabrica();
    if (typeof module === 'object' && module && module.exports) {
        module.exports = modulo;
        return;
    }
    let pagina = {};
    try {
        const nodo = global.document.getElementById('fp-contable-pagina');
        pagina = nodo ? JSON.parse(nodo.textContent) : {};
    } catch (_) {
        pagina = {};
    }
    global.FpContable = modulo.crear({
        fetch: global.fetch.bind(global), document: global.document, pagina: pagina, FormData: global.FormData,
        azar: function (bytes) { return global.crypto.getRandomValues(bytes); },
        esperar: function (ms) { return new Promise(function (listo) { global.setTimeout(listo, ms); }); },
        recargar: function () { global.location.reload(); }
    });
}(typeof window !== 'undefined' ? window : globalThis, function () {
    'use strict';

    const TEXTOS = {
        red: 'No se pudo conectar con el servidor. Revisa tu conexión y vuelve a intentarlo: lo que escribiste sigue aquí.',
        sesion: 'Tu sesión, tu acceso o tu plan cambiaron. Vuelve a cargar la página para continuar.',
        csrf: 'La página caducó (se inició sesión en otra pestaña). Vuelve a cargarla para continuar.',
        grande: 'El envío pesa más de lo que el servidor admite (10 MB). Reduce el archivo e inténtalo de nuevo.',
        servidor: 'El servidor no pudo atender el envío (HTTP {estado}). Vuelve a intentarlo: lo que escribiste sigue aquí.',
        ilegible: 'El servidor no pudo leer el envío (HTTP {estado}). Vuelve a cargar la página e inténtalo de nuevo.',
        desconocido: 'No se pudo completar la operación (HTTP {estado}).',
        recargar: 'Volver a cargar la página',
        recargar_empresa: 'Recargar la empresa activa',
        pendiente: 'pendiente',
        importe: 'Escribe el importe con hasta dos decimales y sin separador de miles (por ejemplo, 1234,50).'
    };
    const MESES = ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto', 'septiembre', 'octubre',
        'noviembre', 'diciembre'];
    // Clave de un error de una fila: `lineas.2.debe`, `filas.7.codigo`, `auxiliares.0.saldo_inicial`.
    const DE_FILA = /^([a-z_]+)\.(\d+)\.([A-Za-z_]\w*)$/;

    function texto(clave, estado) {
        return TEXTOS[clave].replace('{estado}', String(estado));
    }

    /* Qué es una respuesta y qué hacer con ella. Entrada: `{fallo}` si fetch no llegó a responder, o `{estado, redirigida,
       datos}` con `datos` = el objeto JSON del cuerpo o null si el cuerpo no era JSON. Salida:
       `{ok, estado, tipo, codigo, texto, errores, datos, recargar, reintentar}`.

       tipo: ok · red · sesion · csrf · grande · ilegible · servidor (sin JSON) · empresa · reintentar · version · estado ·
       datos · conflicto (409) · validacion (400) · licencia · permiso · acceso (403) · no_existe (404) · metodo (405) · error. */
    function clasificar(r) {
        const datos = r.datos && typeof r.datos === 'object' && !Array.isArray(r.datos) ? r.datos : null;
        const estado = r.fallo ? 0 : r.estado;
        const base = {ok: false, estado: estado, tipo: 'error', codigo: (datos && datos.codigo) || null, texto: '',
            errores: (datos && datos.errores && typeof datos.errores === 'object') ? datos.errores : {}, datos: datos,
            recargar: false, reintentar: false};
        function es(tipo, mensaje, extra) {
            return Object.assign(base, {tipo: tipo, texto: mensaje}, extra || {});
        }
        if (r.fallo) return es('red', TEXTOS.red, {reintentar: true});
        // Una redirección seguida por fetch (al inicio de sesión, a elegir empresa, al panel) o un 2xx que no es JSON.
        if (r.redirigida || estado === 401 || (!datos && estado >= 200 && estado < 400)) {
            return es('sesion', TEXTOS.sesion, {recargar: true});
        }
        if (!datos) {
            if (estado === 413) return es('grande', TEXTOS.grande);
            if (estado === 403) return es('csrf', TEXTOS.csrf, {recargar: true});
            if (estado >= 500) return es('servidor', texto('servidor', estado), {reintentar: true});
            return es('ilegible', texto('ilegible', estado), {recargar: true});
        }
        if (estado >= 200 && estado < 300) return es('ok', '', {ok: true});
        const mensaje = typeof datos.error === 'string' && datos.error ? datos.error : texto('desconocido', estado);
        const codigo = base.codigo;
        if (estado === 409) {
            if (codigo === 'empresa_cambiada' || codigo === 'sin_empresa') return es('empresa', mensaje, {recargar: true});
            if (codigo === 'reintentar') return es('reintentar', mensaje, {reintentar: true});
            if (codigo === 'version') return es('version', mensaje);
            if (codigo === 'estado') return es('estado', mensaje);
            if (codigo === 'datos_por_completar') return es('datos', mensaje);
            return es('conflicto', mensaje);
        }
        if (estado === 400) return es('validacion', mensaje);
        if (estado === 403) {
            if (datos.causa === 'licencia' || datos.plan) return es('licencia', mensaje);
            if (codigo === 'sin_permiso') return es('permiso', mensaje);
            return es('acceso', mensaje, {recargar: true});   // sin empresa activa: 403 sin código
        }
        if (estado === 404) return es('no_existe', mensaje);
        if (estado === 405) return es('metodo', mensaje);
        if (estado >= 500) return es('servidor', mensaje, {reintentar: true});
        return es('error', mensaje);
    }

    // ---------------------------------------------------------------- formato (sin coma flotante ni zona horaria)

    /* Un importe del servidor (texto con dos decimales) como se lee: «1.234,50». null, undefined o '' → `vacio`
       («pendiente» por defecto): un importe desconocido nunca se pinta como cero. */
    function importe(valor, vacio) {
        if (valor === null || valor === undefined || valor === '') return vacio === undefined ? TEXTOS.pendiente : vacio;
        const m = /^(-?)(\d+)(?:\.(\d+))?$/.exec(String(valor).trim());
        if (!m) return String(valor);
        const decimales = ((m[3] || '') + '00').slice(0, Math.max(2, (m[3] || '').length));
        return m[1] + m[2].replace(/\B(?=(\d{3})+(?!\d))/g, '.') + ',' + decimales;
    }

    /* Lo que una persona escribió en un campo de importe → el texto que se envía («1234.50»), '' si lo dejó vacío
       (desconocido: se envía null) o null si no es un importe. Solo cifras y un separador decimal (coma o punto) con
       hasta dos decimales: sin separador de miles, que es lo que hace ambiguo «1.234». */
    function importeEscrito(valor) {
        const limpio = String(valor === null || valor === undefined ? '' : valor).trim();
        if (!limpio) return '';
        const m = /^(\d{1,14})(?:[.,](\d{1,2}))?$/.exec(limpio);
        if (!m) return null;
        return m[1].replace(/^0+(?=\d)/, '') + '.' + ((m[2] || '') + '00').slice(0, 2);
    }

    /* Un instante ISO 8601 → [año, mes, día, hora, minuto] en la hora de Ecuador (UTC−5, sin horario de verano), sin
       pasar por la zona del navegador. El servidor escribe los instantes en UTC («…+00:00» con isoformat, «…Z» si un
       datetime va tal cual en JsonResponse); con otra zona se convierte igual y, sin zona, se deja la hora como llegó.
       null si no es un instante. */
    const INSTANTE = /^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})(?::\d{2}(?:\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?$/;
    const ECUADOR = -300;   // minutos respecto de UTC
    function enEcuador(valor) {
        const m = INSTANTE.exec(String(valor));
        if (!m) return null;
        const p = m.slice(1, 6).map(Number);
        if (!m[6]) return p;
        const zona = m[6] === 'Z' ? 0 : (m[6][0] === '-' ? -1 : 1) * (Number(m[6].slice(1, 3)) * 60 + Number(m[6].slice(-2)));
        const t = new Date(Date.UTC(p[0], p[1] - 1, p[2], p[3], p[4]) + (ECUADOR - zona) * 60000);
        return [t.getUTCFullYear(), t.getUTCMonth() + 1, t.getUTCDate(), t.getUTCHours(), t.getUTCMinutes()];
    }

    function dos(n) {
        return String(n).padStart(2, '0');
    }

    /* «AAAA-MM-DD» → «DD/MM/AAAA»; de un instante, su día en Ecuador. Lo que no tiene esa forma se devuelve como llegó;
       vacío → `vacio` ('' por defecto). */
    function fecha(valor, vacio) {
        if (!valor) return vacio === undefined ? '' : vacio;
        const p = enEcuador(valor);
        if (p) return dos(p[2]) + '/' + dos(p[1]) + '/' + p[0];
        const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(valor));
        return m ? m[3] + '/' + m[2] + '/' + m[1] : String(valor);
    }

    /* Un instante del servidor, en UTC («2026-11-14T14:30:03.654056+00:00») → «14/11/2026 09:30», la hora de Ecuador
       (no la del navegador). */
    function fechaHora(valor, vacio) {
        if (!valor) return vacio === undefined ? '' : vacio;
        const p = enEcuador(valor);
        return p ? dos(p[2]) + '/' + dos(p[1]) + '/' + p[0] + ' ' + dos(p[3]) + ':' + dos(p[4]) : String(valor);
    }

    /* «AAAA-MM» (o una fecha) → «enero de 2026». */
    function mes(valor, vacio) {
        if (!valor) return vacio === undefined ? '' : vacio;
        const m = /^(\d{4})-(\d{2})/.exec(String(valor));
        return m && MESES[Number(m[2]) - 1] ? MESES[Number(m[2]) - 1] + ' de ' + m[1] : String(valor);
    }

    /* Tamaño de un archivo: «1,5 MB», «320 KB», «12 bytes». */
    function tamano(bytes) {
        const n = Number(bytes);
        if (!isFinite(n) || n < 0) return '';
        if (n >= 1048576) return (Math.round(n / 104857.6) / 10).toString().replace('.', ',') + ' MB';
        if (n >= 1024) return Math.round(n / 1024) + ' KB';
        return n + ' bytes';
    }

    const formato = {importe: importe, importeEscrito: importeEscrito, fecha: fecha, fechaHora: fechaHora, mes: mes,
        tamano: tamano};

    // ---------------------------------------------------------------- errores por campo

    /* `{campo: [textos]}` → `[{campo, textos, fila}]`, con `fila = {lista, indice, campo}` si la clave es de una fila
       (`lineas.2.debe`) y null si es de un campo del formulario. */
    function listaDeErrores(errores) {
        return Object.keys(errores || {}).map(function (campo) {
            const valor = errores[campo], m = DE_FILA.exec(campo);
            return {campo: campo, textos: Array.isArray(valor) ? valor.map(String) : [String(valor)],
                fila: m ? {lista: m[1], indice: Number(m[2]), campo: m[3]} : null};
        });
    }

    // ---------------------------------------------------------------- el cliente

    function crear(entorno) {
        const documento = entorno.document || null;
        const pagina = entorno.pagina || {};
        const api = pagina.api || '/contabilidad/api/';
        let secuencia = 0;

        function empresa() {
            return pagina.empresa === undefined || pagina.empresa === null ? '' : String(pagina.empresa);
        }

        function csrf() {
            const cookie = documento && typeof documento.cookie === 'string' ? documento.cookie : '';
            const m = /(?:^|;\s*)csrftoken=([^;]+)/.exec(cookie);
            if (m) return decodeURIComponent(m[1]);
            const campo = documento && documento.querySelector ? documento.querySelector('[name=csrfmiddlewaretoken]') : null;
            return campo ? campo.value : '';
        }

        /* URL de una ruta de la API (`'apertura/3/lineas/'`, sin la barra inicial) o de una ruta absoluta (`'/…'`), con
           la empresa de la pestaña y la consulta (`{clave: valor}`; null, undefined y '' no se envían). */
        function url(ruta, consulta) {
            const base = ruta.charAt(0) === '/' ? ruta : api + ruta;
            const partes = [];
            Object.keys(consulta || {}).forEach(function (clave) {
                const valor = consulta[clave];
                if (clave === 'empresa' || valor === null || valor === undefined || valor === '') return;
                partes.push(encodeURIComponent(clave) + '=' + encodeURIComponent(valor));
            });
            partes.push('empresa=' + encodeURIComponent(empresa()));
            return base + (base.indexOf('?') === -1 ? '?' : '&') + partes.join('&');
        }

        /* URL de una página del recorrido por su código (`paginaUrl('asiento', {id: 12}, {desde: '2026-01-01'})`). */
        function paginaUrl(codigo, parametros, consulta) {
            let destino = (pagina.paginas || {})[codigo];
            if (!destino) throw new Error('Página desconocida: ' + codigo);
            Object.keys(parametros || {}).forEach(function (clave) {
                destino = destino.replace('{' + clave + '}', encodeURIComponent(parametros[clave]));
            });
            const partes = Object.keys(consulta || {}).filter(function (clave) {
                return consulta[clave] !== null && consulta[clave] !== undefined && consulta[clave] !== '';
            }).map(function (clave) { return encodeURIComponent(clave) + '=' + encodeURIComponent(consulta[clave]); });
            return destino + (partes.length ? '?' + partes.join('&') : '');
        }

        /* Clave de envío nueva: 32 caracteres hexadecimales (el formato que pide el servidor: 8 a 40 de [A-Za-z0-9_-]). */
        function clave() {
            const bytes = new Uint8Array(16);
            if (entorno.azar) entorno.azar(bytes);
            else for (let i = 0; i < bytes.length; i++) bytes[i] = Math.floor(Math.random() * 256);
            return Array.prototype.map.call(bytes, function (b) { return ('0' + b.toString(16)).slice(-2); }).join('');
        }

        /* La clave de un formulario: la misma en cada reintento (fallo de red, 409 `reintentar`, error de validación) y
           otra después de un éxito o cuando cambia lo que se envía (otro archivo): `renovar()`. `inicial`: la que sugirió
           el servidor para el primer formulario de la página (`FpContable.pagina.clave_sugerida`). */
        function clavero(inicial) {
            let actual = inicial || clave();
            return {
                get valor() { return actual; },
                renovar: function () { actual = clave(); return actual; }
            };
        }

        async function pedir(metodo, ruta, opciones) {
            const cabeceras = {'Accept': 'application/json'};
            const peticion = {method: metodo, headers: cabeceras, credentials: 'same-origin', cache: 'no-store'};
            if (metodo !== 'GET') {
                cabeceras['X-CSRFToken'] = csrf();
                if (opciones.formulario) {
                    peticion.body = opciones.formulario;   // multipart: el navegador pone el Content-Type con su límite
                } else {
                    cabeceras['Content-Type'] = 'application/json';
                    peticion.body = JSON.stringify(Object.assign({}, opciones.datos || {}, {empresa: Number(empresa()) || empresa()}));
                }
            }
            let respuesta;
            try {
                respuesta = await entorno.fetch(url(ruta, opciones.consulta), peticion);
            } catch (_) {
                return clasificar({fallo: true});
            }
            let datos = null;
            const tipo = (respuesta.headers && respuesta.headers.get('Content-Type')) || '';
            if (tipo.indexOf('json') !== -1) {
                try {
                    datos = await respuesta.json();
                } catch (_) {
                    datos = null;   // decía ser JSON y no lo era: se trata como cualquier respuesta ilegible
                }
            }
            return clasificar({estado: respuesta.status, redirigida: !!respuesta.redirected, datos: datos});
        }

        /* Un envío con su clave y sus reintentos: repite solo, hasta `reintentos` veces, el 409 `reintentar` (nada quedó
           guardado y la misma clave es segura); renueva la clave del clavero cuando la respuesta es un éxito. */
        async function conClave(metodo, ruta, opciones, armar) {
            const elClavero = opciones.clavero || null;
            const intentos = opciones.reintentos === undefined ? 2 : opciones.reintentos;
            let respuesta;
            for (let intento = 0; ; intento++) {
                respuesta = await pedir(metodo, ruta, armar(elClavero ? elClavero.valor : null));
                if (respuesta.tipo !== 'reintentar' || intento >= intentos) break;
                if (entorno.esperar) await entorno.esperar(300 * (intento + 1));
            }
            if (respuesta.ok && elClavero) elClavero.renovar();
            return respuesta;
        }

        /* GET de la API. `leer('diario/', {desde: '2026-01-01'})`. */
        function leer(ruta, consulta) {
            return pedir('GET', ruta, {consulta: consulta});
        }

        /* Envío JSON. `enviar('apertura/3/validar/', {version: 4})`; opciones: `metodo` ('POST' por defecto; 'PATCH'),
           `clavero` (pone su `clave` en el cuerpo), `consulta`, `reintentos`. */
        function enviar(ruta, datos, opciones) {
            const o = opciones || {};
            return conClave(o.metodo || 'POST', ruta, o, function (claveDelEnvio) {
                const cuerpo = Object.assign({}, datos || {});
                if (claveDelEnvio) cuerpo.clave = claveDelEnvio;
                return {datos: cuerpo, consulta: o.consulta};
            });
        }

        /* Envío de un archivo (multipart, siempre POST). `campos`: un `FormData` o `{nombre: valor}` (un File o Blob va
           tal cual; null y undefined no se envían). Añade `empresa` y, con `clavero`, `clave`. */
        function subir(ruta, campos, opciones) {
            const o = opciones || {};
            return conClave('POST', ruta, o, function (claveDelEnvio) {
                const Formulario = entorno.FormData || FormData;
                const formulario = new Formulario();
                if (campos && typeof campos.forEach === 'function' && typeof campos.append === 'function') {
                    campos.forEach(function (valor, nombre) {
                        if (nombre !== 'empresa' && nombre !== 'clave') formulario.append(nombre, valor);
                    });
                    if (!claveDelEnvio && campos.get && campos.get('clave')) formulario.append('clave', campos.get('clave'));
                } else {
                    Object.keys(campos || {}).forEach(function (nombre) {
                        const valor = campos[nombre];
                        if (nombre === 'empresa' || valor === null || valor === undefined) return;
                        if (nombre === 'clave' && claveDelEnvio) return;
                        formulario.append(nombre, valor);
                    });
                }
                formulario.append('empresa', empresa());
                if (claveDelEnvio) formulario.append('clave', claveDelEnvio);
                return {formulario: formulario, consulta: o.consulta};
            });
        }

        // ------------------------------------------------------------ pantalla: mensajes, errores por campo y ocupado

        function nodo(etiqueta, atributos, hijos) {
            const elemento = documento.createElement(etiqueta);
            Object.keys(atributos || {}).forEach(function (nombre) {
                const valor = atributos[nombre];
                if (valor === null || valor === undefined || valor === false) return;
                if (nombre === 'class') elemento.className = valor;
                else if (nombre === 'text') elemento.textContent = valor;
                else if (nombre === 'hidden') elemento.hidden = !!valor;
                else if (nombre.slice(0, 2) === 'on' && typeof valor === 'function') elemento.addEventListener(nombre.slice(2), valor);
                else elemento.setAttribute(nombre, valor === true ? '' : valor);
            });
            (hijos || []).forEach(function (hijo) {
                if (hijo === null || hijo === undefined || hijo === false) return;
                elemento.appendChild(typeof hijo === 'string' ? documento.createTextNode(hijo) : hijo);
            });
            return elemento;
        }

        /* Mensaje en la página (no en una ventana): `avisar('Guardado.', 'exito')`. `tipo`: exito · error · aviso · info.
           `opciones.recargar`: añade el botón de volver a cargar (`'empresa'`: «Recargar la empresa activa»);
           `opciones.caja`: otro elemento donde pintarlo (por defecto, `#fpContableMensaje`); `opciones.detalle`: lista
           de textos que van debajo. Sin texto, lo oculta. Devuelve la caja. */
        function avisar(mensaje, tipo, opciones) {
            const o = opciones || {};
            const caja = o.caja || documento.getElementById('fpContableMensaje');
            if (!caja) return null;
            while (caja.firstChild) caja.removeChild(caja.firstChild);
            if (!mensaje) {
                caja.hidden = true;
                return caja;
            }
            const clases = {exito: 'alert-success', error: 'alert-danger', aviso: 'alert-warning', info: 'alert-info'};
            caja.className = 'alert ' + (clases[tipo] || clases.info);
            caja.setAttribute('role', tipo === 'error' ? 'alert' : 'status');
            caja.appendChild(nodo('span', {text: mensaje}));
            if (o.detalle && o.detalle.length) {
                caja.appendChild(nodo('ul', {class: 'mb-0 mt-2'}, o.detalle.map(function (linea) {
                    return nodo('li', {text: linea});
                })));
            }
            if (o.recargar) {
                caja.appendChild(nodo('button', {type: 'button', class: 'btn btn-outline-secondary d-block mt-2',
                    text: o.recargar === 'empresa' ? TEXTOS.recargar_empresa : TEXTOS.recargar,
                    onclick: function () { if (entorno.recargar) entorno.recargar(); }}));
            }
            caja.hidden = false;
            if (caja.focus) caja.focus();
            return caja;
        }

        /* Pinta una respuesta que no fue un éxito: su texto, los errores que no encontraron campo y, si hace falta, el
           botón de recargar. Devuelve la respuesta, para encadenar. */
        function avisarDe(respuesta, opciones) {
            const o = Object.assign({}, opciones || {});
            if (respuesta.ok) return respuesta;
            if (respuesta.recargar) o.recargar = respuesta.tipo === 'empresa' ? 'empresa' : true;
            avisar(respuesta.texto, 'error', o);
            return respuesta;
        }

        function quitarErrores(contenedor) {
            if (!contenedor) return;
            Array.prototype.forEach.call(contenedor.querySelectorAll('.invalid-feedback[data-fp-error]'), function (n) {
                n.parentNode.removeChild(n);
            });
            Array.prototype.forEach.call(contenedor.querySelectorAll('[aria-invalid="true"]'), function (campo) {
                campo.removeAttribute('aria-invalid');
                campo.classList.remove('is-invalid');
                if (campo.getAttribute('aria-describedby') === campo.getAttribute('data-fp-error-id')) {
                    campo.removeAttribute('aria-describedby');
                }
                campo.removeAttribute('data-fp-error-id');
            });
        }

        function campoDe(contenedor, error) {
            const porNombre = function (raiz, nombre) {
                return raiz.querySelector('[name="' + nombre + '"]') || raiz.querySelector('[data-campo="' + nombre + '"]');
            };
            if (error.fila) {
                const fila = contenedor.querySelector('[data-lista="' + error.fila.lista + '"] [data-fila="' + error.fila.indice + '"]')
                    || contenedor.querySelector('[data-fila="' + error.fila.indice + '"]');
                if (fila) {
                    const enFila = porNombre(fila, error.fila.campo);
                    if (enFila) return enFila;
                }
            }
            return porNombre(contenedor, error.campo);
        }

        /* Marca en `contenedor` (un formulario o cualquier elemento) cada error de `{campo: [textos]}` junto a su campo
           (`[name=campo]` o `[data-campo=campo]`; el de una fila, dentro de `[data-fila=<n>]`): `is-invalid`,
           `aria-invalid` y el texto enlazado con `aria-describedby`. Antes quita los que hubiera. Devuelve los textos
           de los errores que no encontraron campo, para mostrarlos con `avisar`. El foco va al primer campo marcado. */
        function pintarErrores(contenedor, errores) {
            quitarErrores(contenedor);
            const sueltos = [];
            let primero = null;
            listaDeErrores(errores).forEach(function (error) {
                const campo = contenedor ? campoDe(contenedor, error) : null;
                if (!campo) {
                    sueltos.push(error.textos.join(' '));
                    return;
                }
                const id = 'fpError' + (++secuencia);
                campo.classList.add('is-invalid');
                campo.setAttribute('aria-invalid', 'true');
                campo.setAttribute('aria-describedby', id);
                campo.setAttribute('data-fp-error-id', id);
                const detalle = nodo('div', {class: 'invalid-feedback d-block', id: id, 'data-fp-error': true,
                    text: error.textos.join(' ')});
                campo.parentNode.insertBefore(detalle, campo.nextSibling);
                primero = primero || campo;
            });
            if (primero && primero.focus) primero.focus();
            return sueltos;
        }

        /* Mientras dura `tarea` (una función que devuelve una promesa), desactiva los botones de `contenedor` y lo marca
           `aria-busy`: un doble clic no manda dos envíos. Si ya hay una tarea en marcha en ese contenedor, no empieza
           otra y devuelve null. */
        async function ocupado(contenedor, tarea) {
            if (contenedor.getAttribute('aria-busy') === 'true') return null;
            const botones = Array.prototype.filter.call(contenedor.querySelectorAll('button, input[type="submit"]'),
                function (boton) { return !boton.disabled; });
            contenedor.setAttribute('aria-busy', 'true');
            botones.forEach(function (boton) { boton.disabled = true; });
            try {
                return await tarea();
            } finally {
                contenedor.removeAttribute('aria-busy');
                botones.forEach(function (boton) { boton.disabled = false; });
            }
        }

        return {
            pagina: pagina, TEXTOS: TEXTOS, formato: formato, clasificar: clasificar, listaDeErrores: listaDeErrores,
            empresa: empresa, csrf: csrf, url: url, paginaUrl: paginaUrl, clave: clave, clavero: clavero,
            leer: leer, enviar: enviar, subir: subir,
            nodo: nodo, avisar: avisar, avisarDe: avisarDe, pintarErrores: pintarErrores, quitarErrores: quitarErrores,
            ocupado: ocupado
        };
    }

    return {crear: crear, clasificar: clasificar, formato: formato, listaDeErrores: listaDeErrores, TEXTOS: TEXTOS};
}));
