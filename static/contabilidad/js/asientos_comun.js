/* Lógica sin DOM de las pantallas «Asientos manuales» (la bandeja de borradores y asientos registrados) y «Nuevo
   asiento» (alta y edición del borrador, confirmar, descartar y reversar), del recorrido contable, paquete U5: las rutas
   de la API (las de P6, core/contabilidad/vistas_asientos.py), los nombres de estados, tipos y conceptos tributarios, la
   consulta de la bandeja, la marca «Sin respaldo», qué puede hacer quien mira, qué se envía al guardar (las líneas con
   sus importes tal como se escribieron, por fp.formato.importeEscrito) y qué hacer con cada respuesta. La usan
   asientos.js y asiento_nuevo.js (`window.FpAsientos`); con Node la prueba tests/frontend/asientos.test.cjs.

   Aquí no hay ninguna regla del libro: las decide el servidor. Lo que se revisa antes de enviar es solo lo que no se
   puede enviar (una fila vacía, una cuenta que no está en la lista, un importe que no es un importe); los totales del pie
   son presentación (centavos enteros, BigInt), y el cuadre que vale es el del servidor. */
(function (global, fabrica) {
    'use strict';
    const modulo = fabrica();
    if (typeof module === 'object' && module && module.exports) {
        module.exports = modulo;
        return;
    }
    global.FpAsientos = modulo;
}(typeof window !== 'undefined' ? window : globalThis, function () {
    'use strict';

    // Rutas de la API (bajo /contabilidad/api/): las comprueba tests/test_pagina_asientos.py contra las URL del servidor.
    // Los id de `asientos/` son de expediente; el de `reversar`, de asiento.
    const RUTAS = {
        asientos: 'asientos/',
        expediente: 'asientos/{id}/',
        manuales: 'asientos/manuales/',
        manual: 'asientos/manuales/{id}/',
        descartar: 'asientos/manuales/{id}/descartar/',
        confirmar: 'asientos/{id}/confirmar/',
        reversar: 'diario/{id}/reversar/',
        cuentas: 'cuentas/'
    };
    // Los de core/contabilidad/modelos_libro.py (ESTADOS_EXPEDIENTE), en su orden; el nombre es el de la pantalla.
    const ESTADOS = {pendiente: 'Pendiente', borrador: 'Borrador', con_excepcion: 'Con excepción', confirmado: 'Confirmado',
        anulado: 'Anulado (reversado)', sin_efecto: 'Sin efecto', descartado: 'Descartado'};
    // Cómo se ve cada estado (las marcas de fp-work-tag).
    const MARCAS = {pendiente: 'pendiente', borrador: 'revisar', con_excepcion: 'pendiente', confirmado: 'completada',
        anulado: 'descartada', sin_efecto: 'descartada', descartado: 'descartada'};
    // Los de core/contabilidad/asientos_manuales.py (TIPOS).
    const TIPOS = {manual: 'Manual', ajuste: 'De ajuste'};
    // Los de core/contabilidad/modelos_libro.py (TIPOS_TERCERO), sin el vacío.
    const TERCEROS = {cliente: 'Cliente', proveedor: 'Proveedor', otro: 'Otro'};
    // Los de core/contabilidad/conceptos.py (CONCEPTOS_TRIBUTARIOS), en su orden.
    const CONCEPTOS_TRIBUTARIOS = [
        ['iva_ventas', 'IVA en ventas'],
        ['iva_compras_credito', 'IVA en compras con derecho a crédito tributario'],
        ['iva_compras_sin_credito', 'IVA en compras sin derecho a crédito tributario'],
        ['ret_renta_por_pagar', 'Retenciones de renta por pagar'],
        ['ret_iva_por_pagar', 'Retenciones de IVA por pagar'],
        ['ret_renta_recibida', 'Retenciones de renta recibidas'],
        ['ret_iva_recibida', 'Retenciones de IVA recibidas']
    ];
    const ORIGENES = {manual: 'Asiento manual', aplicacion_auxiliar: 'Cobro o pago de la cartera inicial'};
    // Los filtros de la bandeja que se leen de la URL y se envían a la API (bandeja._filtros).
    const FILTROS = ['mes', 'estado', 'origen_tipo', 'sin_respaldo', 'codigo', 'pagina'];
    const TODOS = 'todos';
    // Expedientes por página de la bandeja (la API admite de 1 a 500).
    const POR_PAGINA = 50;
    // Lo que admite el servidor (asientos_manuales.TEXTO_MAX, LINEAS_MAX; respaldo_exigido, la referencia).
    const LIMITES = {texto: 300, referencia: 100, lineas: 500, concepto_linea: 200, identificacion: 20, nombre: 200};
    // Rechazos del libro al confirmar que son de la fecha del asiento: van junto a su campo.
    const DE_LA_FECHA = ['periodo_cerrado', 'anterior_al_corte', 'ejercicio_cerrado', 'fecha_futura', 'fecha_de_corte'];
    const TEXTOS = {
        fila_vacia: 'Fila vacía: escribe la cuenta y el importe, o quita la fila.',
        sin_cuenta: 'Elige la cuenta de esta línea.',
        cuenta_desconocida: 'Elige una cuenta de la lista: escribe su código o su nombre y elige una de las sugerencias.',
        tercero_sin_tipo: 'Elige si el tercero es cliente, proveedor u otro, o deja vacíos sus datos.',
        importe: 'Escribe el importe con hasta dos decimales y sin separador de miles (por ejemplo, 1234,50).'
    };
    const MESES = ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto', 'septiembre', 'octubre',
        'noviembre', 'diciembre'];

    function ruta(nombre, id) {
        const plantilla = RUTAS[nombre];
        if (!plantilla) throw new Error('Ruta desconocida: ' + nombre);
        if (plantilla.indexOf('{id}') === -1) return plantilla;
        if (id === null || id === undefined || id === '') throw new Error('La ruta ' + nombre + ' necesita un id');
        return plantilla.replace('{id}', encodeURIComponent(id));
    }

    function plural(n, uno, varios) {
        return n + ' ' + (n === 1 ? uno : varios);
    }

    function mes(valor) {
        const m = /^(\d{4})-(\d{2})/.exec(String(valor || ''));
        return m && MESES[Number(m[2]) - 1] ? MESES[Number(m[2]) - 1] + ' de ' + m[1] : String(valor || '');
    }

    // ---------------------------------------------------------------- un expediente

    function estadoDe(expediente) {
        return ESTADOS[expediente && expediente.estado] || (expediente && expediente.estado) || '';
    }

    function marcaDe(expediente) {
        return MARCAS[expediente && expediente.estado] || null;
    }

    function esManual(expediente) {
        return !!expediente && expediente.origen === 'manual';
    }

    /* La marca «Sin respaldo» (respuesta 3 de la propietaria; P14): solo si la API dice `sin_respaldo: true` (`null` es «su
       marca la da otro flujo», el de la cartera) y nunca en un descartado, que no llegó al libro ni cuenta en
       `resumen.sin_respaldo`. */
    function sinRespaldo(expediente) {
        return !!expediente && expediente.sin_respaldo === true && expediente.estado !== 'descartado';
    }

    /* Qué es el expediente, como texto: «Asiento manual», «Asiento de ajuste» o «Cobro o pago de la cartera inicial». */
    function origenDe(expediente) {
        if (!expediente) return '';
        if (expediente.origen === 'manual') return expediente.evento === 'ajuste' ? 'Asiento de ajuste' : 'Asiento manual';
        return ORIGENES[expediente.origen] || expediente.origen;
    }

    /* El concepto que se lee en la lista: el del asiento o, en un cobro de la cartera, el tercero y su documento. */
    function conceptoDe(expediente) {
        if (!expediente) return '';
        if (expediente.concepto) return expediente.concepto;
        const d = expediente.documento;
        return [expediente.tercero, d && d.numero ? 'documento ' + d.numero : ''].filter(Boolean).join(' · ') || '—';
    }

    /* La página del recorrido que abre un expediente desde la lista: `{codigo, parametros, consulta, texto}`. Un manual
       se abre en «Nuevo asiento» con `?expediente=<id>` (editable si es un borrador que el rol puede editar; si no, para
       verlo); uno de la cartera inicial, en la cartera (se contabiliza y se anula allí). */
    function enlaceDe(expediente) {
        if (!expediente) return null;
        if (!esManual(expediente)) {
            return {codigo: 'cartera', parametros: null, consulta: {}, texto: 'Ver en la cartera inicial'};
        }
        const editable = expediente.estado === 'borrador' && !!(expediente.capacidades && expediente.capacidades.editar_lineas);
        return {codigo: 'asiento_nuevo', parametros: null, consulta: {expediente: expediente.id},
            texto: editable ? 'Abrir el borrador' : 'Ver el asiento'};
    }

    // ---------------------------------------------------------------- la bandeja

    /* Los filtros que trae la URL de la bandeja (`location.search`): solo los suyos (nunca `empresa`), sin vacíos. */
    function consultaDesde(busqueda) {
        const consulta = {};
        new URLSearchParams(String(busqueda || '')).forEach(function (valor, clave) {
            if (FILTROS.indexOf(clave) !== -1 && valor.trim()) consulta[clave] = valor.trim();
        });
        return consulta;
    }

    /* La consulta de GET asientos/ con lo del formulario (`{mes, todos, estado, origen_tipo, sin_respaldo}`), lo que la
       URL trae además (`codigo`) y la página. «Todos los meses» es `mes=todos`. */
    function consultaDeLaBandeja(valores, extra, pagina) {
        const consulta = {};
        const v = valores || {};
        if (v.todos) consulta.mes = TODOS;
        else if (String(v.mes || '').trim()) consulta.mes = String(v.mes).trim();
        ['estado', 'origen_tipo', 'sin_respaldo'].forEach(function (campo) {
            const valor = String(v[campo] || '').trim();
            if (valor) consulta[campo] = valor;
        });
        if (extra && extra.codigo) consulta.codigo = String(extra.codigo);
        if (pagina && Number(pagina) > 1) consulta.pagina = String(pagina);
        consulta.por_pagina = String(POR_PAGINA);
        return consulta;
    }

    function busquedaDe(consulta) {
        const partes = FILTROS.filter(function (c) { return consulta[c]; }).map(function (c) {
            return encodeURIComponent(c) + '=' + encodeURIComponent(consulta[c]);
        });
        return partes.length ? '?' + partes.join('&') : '';
    }

    /* Los borradores de otros meses (`resumen.pendientes`, de todos los meses) para el aviso «tienes borradores en …»:
       `[{mes, cantidad, texto}]`, sin el mes que se está mirando. */
    function pendientesDeOtrosMeses(resumen, mesVisto) {
        return ((resumen && resumen.pendientes) || []).filter(function (p) {
            return mesVisto === TODOS || p.mes !== mesVisto;
        }).map(function (p) {
            return {mes: p.mes, cantidad: p.cantidad, texto: plural(p.cantidad, 'borrador', 'borradores') + ' en ' + mes(p.mes)};
        });
    }

    /* Los contadores del resumen que se pintan (los estados con algo), en el orden del modelo. */
    function contadores(resumen) {
        const por = (resumen && resumen.por_estado) || {};
        return Object.keys(ESTADOS).filter(function (e) { return por[e]; }).map(function (e) {
            return {estado: e, texto: ESTADOS[e], cantidad: por[e]};
        });
    }

    function paginas(paginacion) {
        const p = paginacion || {pagina: 1, paginas: 1, total: 0};
        return {pagina: p.pagina, paginas: p.paginas, anterior: p.pagina > 1 ? Math.min(p.pagina - 1, p.paginas) : null,
            siguiente: p.pagina < p.paginas ? p.pagina + 1 : null,
            texto: 'Página ' + p.pagina + ' de ' + p.paginas + ' · ' + plural(p.total || 0, 'expediente', 'expedientes')};
    }

    // ---------------------------------------------------------------- quién puede qué

    function acciones(funciones) {
        const f = funciones && funciones.asientos_manuales;
        const a = (f && f.estado === 'disponible' && f.acciones) || {};
        return {ver: !!a.ver, registrar: !!a.registrar, confirmar: !!a.confirmar, reversar: !!a.reversar};
    }

    /* El modo de la pantalla del asiento: `nuevo` (sin expediente y el rol registra), `editar` (un borrador manual que el
       rol puede editar), `ver` (todo lo demás que se puede abrir) o `sin_permiso` (sin expediente y el rol no registra:
       Consulta, plan vencido, la función sin construir o con datos por completar). */
    function modo(funciones, expediente) {
        if (!expediente) return acciones(funciones).registrar ? 'nuevo' : 'sin_permiso';
        if (esManual(expediente) && expediente.estado === 'borrador' && expediente.capacidades
            && expediente.capacidades.editar_lineas) return 'editar';
        return 'ver';
    }

    /* Los botones de la pantalla del asiento: `guardar` y `confirmar` («Guardar y confirmar») al escribir; `descartar`
       en un borrador que lo admite; `reversar` en un manual confirmado cuyo asiento sigue vigente (`capacidades.reversar`,
       que ya mira el rol). */
    function botones(funciones, expediente) {
        const m = modo(funciones, expediente);
        const cap = (expediente && expediente.capacidades) || {};
        const escribe = m === 'nuevo' || m === 'editar';
        return {guardar: escribe, confirmar: escribe && acciones(funciones).confirmar, descartar: m === 'editar' && !!cap.descartar,
            reversar: !!expediente && esManual(expediente) && !!cap.reversar && !!expediente.asiento};
    }

    // ---------------------------------------------------------------- las cuentas de las líneas

    function normal(texto) {
        return String(texto === null || texto === undefined ? '' : texto).normalize('NFD').replace(/[̀-ͯ]/g, '')
            .replace(/\s+/g, ' ').trim().toLowerCase();
    }

    function etiquetaDeCuenta(cuenta) {
        return cuenta ? cuenta.codigo + ' · ' + cuenta.nombre : '';
    }

    /* El índice de las cuentas (GET cuentas/): por su etiqueta («1.1.02 · Bancos») y por su código, todas (también las de
       grupo y las desactivadas: así el servidor dice por qué no valen); `opciones`, las que se ofrecen al escribir (de
       movimiento y activas). `mas`: cuentas que ya vienen en un borrador (`{id, codigo, nombre}`). */
    function indiceDeCuentas(cuentas, mas) {
        const porTexto = {}, porCodigo = {}, opciones = [];
        function poner(c) {
            if (!c || c.id === undefined || c.id === null) return;
            porTexto[normal(etiquetaDeCuenta(c))] = porTexto[normal(etiquetaDeCuenta(c))] || c;
            porCodigo[normal(c.codigo)] = porCodigo[normal(c.codigo)] || c;
        }
        (cuentas || []).forEach(function (c) {
            poner(c);
            if (c.tipo === 'movimiento' && c.activa) opciones.push({valor: etiquetaDeCuenta(c), id: c.id});
        });
        (mas || []).forEach(poner);
        return {porTexto: porTexto, porCodigo: porCodigo, opciones: opciones};
    }

    /* La cuenta que alguien escribió: su etiqueta exacta o su código (sin distinguir mayúsculas, tildes ni espacios de
       sobra); null si no es ninguna. */
    function cuentaDe(texto, indice) {
        const t = normal(texto);
        if (!t || !indice) return null;
        return indice.porTexto[t] || indice.porCodigo[t] || null;
    }

    // ---------------------------------------------------------------- lo que se envía

    function vacio(valor) {
        return !String(valor === null || valor === undefined ? '' : valor).trim();
    }

    /* Las líneas del formulario (`[{cuenta, debe, haber, concepto, tercero_tipo, tercero_identificacion, tercero_nombre,
       concepto_tributario}]`, en el orden de la pantalla) → `{lineas, errores}`: `lineas`, las del envío (`{cuenta_id, debe,
       haber, concepto, tercero, concepto_tributario}`, una por fila y en el mismo orden, así el `lineas.N` de un error del
       servidor es la fila N); `errores`, lo que no se puede enviar, con las claves del servidor (`lineas.N.cuenta_id`,
       `lineas.N.debe`…). Los importes viajan como se escribieron, por `formato.importeEscrito`: vacío → null. */
    function lineasDelEnvio(filas, indice, formato) {
        const errores = {}, lineas = [];
        function falla(i, campo, texto) {
            errores['lineas.' + i + '.' + campo] = [texto];
        }
        (filas || []).forEach(function (fila, i) {
            const v = fila || {};
            const todo = ['cuenta', 'debe', 'haber', 'concepto', 'tercero_tipo', 'tercero_identificacion', 'tercero_nombre',
                'concepto_tributario'];
            if (todo.every(function (c) { return vacio(v[c]); })) {
                falla(i, 'cuenta_id', TEXTOS.fila_vacia);
                lineas.push(null);
                return;
            }
            const cuenta = cuentaDe(v.cuenta, indice);
            if (vacio(v.cuenta)) falla(i, 'cuenta_id', TEXTOS.sin_cuenta);
            else if (!cuenta) falla(i, 'cuenta_id', TEXTOS.cuenta_desconocida);
            const importes = {};
            ['debe', 'haber'].forEach(function (lado) {
                const escrito = formato.importeEscrito(v[lado]);
                if (escrito === null) falla(i, lado, TEXTOS.importe);
                importes[lado] = escrito ? escrito : null;
            });
            let tercero = null;
            const tipo = String(v.tercero_tipo || '').trim();
            if (tipo) {
                tercero = {tipo: tipo, identificacion: String(v.tercero_identificacion || '').trim(),
                    nombre: String(v.tercero_nombre || '').trim()};
            } else if (!vacio(v.tercero_identificacion) || !vacio(v.tercero_nombre)) {
                falla(i, 'tercero', TEXTOS.tercero_sin_tipo);
            }
            lineas.push({cuenta_id: cuenta ? cuenta.id : null, debe: importes.debe, haber: importes.haber,
                concepto: String(v.concepto || ''), tercero: tercero, concepto_tributario: String(v.concepto_tributario || '')});
        });
        return {lineas: lineas, errores: errores};
    }

    /* El cuerpo del alta o de la edición (sin clave ni versión, que ponen el clavero y la pantalla): todos los campos del
       formulario, tal como se escribieron (los recorta el servidor). En la edición va todo: lo que no cambió es igual a lo
       guardado y el servidor no sube la versión si nada cambió. */
    function datosDelBorrador(valores, lineas) {
        const v = valores || {};
        return {tipo: String(v.tipo || ''), fecha: String(v.fecha || ''), concepto: String(v.concepto || ''),
            motivo: String(v.motivo || ''), referencia: String(v.referencia || ''), lineas: lineas};
    }

    /* Lo que un expediente guardado tiene, con la forma del formulario (para pintarlo y para saber si lo escrito cambió). */
    function valoresDe(expediente) {
        const e = expediente || {};
        const importe = function (v) { return v && v !== '0.00' ? v : ''; };
        return {tipo: e.evento || 'manual', fecha: e.fecha || '', concepto: e.concepto || '', motivo: e.motivo || '',
            referencia: e.referencia || '',
            lineas: (e.lineas || []).map(function (l) {
                const t = l.tercero || {};
                return {cuenta: etiquetaDeCuenta(l.cuenta), debe: importe(l.debe), haber: importe(l.haber), concepto: l.concepto || '',
                    tercero_tipo: t.tipo || '', tercero_identificacion: t.identificacion || '', tercero_nombre: t.nombre || '',
                    concepto_tributario: l.concepto_tributario || ''};
            })};
    }

    /* Lo escrito en el formulario ya es lo guardado en el expediente (mismo envío): así «Guardar y confirmar» no edita
       lo que no cambió. */
    function mismoContenido(valores, filas, expediente, indice, formato) {
        if (!expediente) return false;
        const escrito = lineasDelEnvio(filas, indice, formato);
        if (Object.keys(escrito.errores).length) return false;
        const guardado = valoresDe(expediente);
        const deLoGuardado = lineasDelEnvio(guardado.lineas, indiceDeCuentas([], (expediente.lineas || []).map(function (l) {
            return l.cuenta;
        })), formato);
        const a = datosDelBorrador(recortar(valores), escrito.lineas.map(recortarLinea));
        const b = datosDelBorrador(guardado, deLoGuardado.lineas.map(recortarLinea));
        return JSON.stringify(a) === JSON.stringify(b);
    }

    function recortar(valores) {
        const salida = {};
        Object.keys(valores || {}).forEach(function (k) { salida[k] = String(valores[k] || '').replace(/\s+/g, ' ').trim(); });
        return salida;
    }

    function recortarLinea(linea) {
        return Object.assign({}, linea, {concepto: String(linea.concepto || '').replace(/\s+/g, ' ').trim()});
    }

    // ---------------------------------------------------------------- los totales del pie (presentación)

    function centavos(escrito) {
        const m = /^(\d+)\.(\d{2})$/.exec(String(escrito || ''));
        return m ? BigInt(m[1]) * 100n + BigInt(m[2]) : null;
    }

    function texto(n) {
        const negativo = n < 0n, a = negativo ? -n : n;
        return (negativo ? '-' : '') + String(a / 100n) + '.' + String(a % 100n).padStart(2, '0');
    }

    /* Los totales de lo escrito: `{debe, haber, diferencia, cuadra, completos}` (texto con dos decimales). `completos` es
       falso si algún importe no se pudo leer (no se suma). Es lo que la persona ve mientras escribe: el cuadre que vale
       es el del servidor (`totales.cuadra`). */
    function totalesEscritos(filas, formato) {
        let debe = 0n, haber = 0n, completos = true;
        (filas || []).forEach(function (fila) {
            ['debe', 'haber'].forEach(function (lado) {
                const escrito = formato.importeEscrito(fila && fila[lado]);
                if (escrito === null) { completos = false; return; }
                const n = centavos(escrito);
                if (n === null) return;
                if (lado === 'debe') debe += n; else haber += n;
            });
        });
        const diferencia = debe > haber ? debe - haber : haber - debe;
        return {debe: texto(debe), haber: texto(haber), diferencia: texto(diferencia), cuadra: debe === haber && debe > 0n,
            completos: completos};
    }

    // ---------------------------------------------------------------- las respuestas

    /* Qué hace la pantalla con una respuesta de guardar, confirmar o descartar que no fue un éxito (la de FpContable):
       - `abrir`: 409 `clave_usada` con `asiento` (este formulario ya se guardó como ese borrador): abrirlo sin recargar y
         sin perder lo escrito;
       - `version`: 409 `version` (otra persona lo cambió; trae el de ahora);
       - `releer`: 409 `estado` o `ya_confirmado` (ya no está en borrador; trae el de ahora);
       - `cartera`: 409 `no_es_manual` (un expediente de la cartera inicial);
       - `excepciones`: 409 `con_excepciones` (no cuadra: trae `excepciones`);
       - `errores`: 400 con `errores` (de campo o de línea, también los del libro al confirmar: cuenta desactivada…) o un
         rechazo de la fecha (período cerrado, anterior al corte) → `{fecha: [texto]}`;
       - `aviso`: lo demás (empresa cambiada, sesión, CSRF, 413, red, permiso, licencia…), a la caja de mensajes. */
    function queHacerCon(respuesta) {
        const r = respuesta || {};
        const datos = r.datos || {};
        if (r.ok) return {accion: 'ok'};
        if (r.codigo === 'clave_usada') {
            return datos.asiento && datos.asiento.id ? {accion: 'abrir', expediente: datos.asiento} : {accion: 'aviso'};
        }
        if (r.tipo === 'version') return {accion: 'version', expediente: datos.asiento || null};
        if (r.tipo === 'estado' || r.codigo === 'ya_confirmado') return {accion: 'releer', expediente: datos.asiento || null};
        if (r.codigo === 'no_es_manual') return {accion: 'cartera', recurso: datos.recurso || null};
        if (r.codigo === 'con_excepciones') return {accion: 'excepciones', excepciones: datos.excepciones || []};
        if (r.errores && Object.keys(r.errores).length && (r.estado === 400 || r.tipo === 'validacion')) {
            return {accion: 'errores', errores: r.errores};
        }
        if (DE_LA_FECHA.indexOf(r.codigo) !== -1) return {accion: 'errores', errores: {fecha: [r.texto]}};
        return {accion: 'aviso'};
    }

    /* Los avisos del expediente por cuenta (`cuenta_con_detalle`, H7): `{cuenta_id: [texto]}`, con el texto del servidor
       tal cual. No impiden guardar ni confirmar. */
    function avisosPorCuenta(expediente) {
        const por = {};
        ((expediente && expediente.avisos) || []).forEach(function (a) {
            if (a.cuenta_id === undefined || a.cuenta_id === null) return;
            (por[a.cuenta_id] = por[a.cuenta_id] || []).push(a.texto);
        });
        return por;
    }

    /* El mes de una fecha `AAAA-MM-DD`: `{desde, hasta}` (null si no es una fecha). Para enlazar el mayor y el balance del
       mes del asiento. */
    function mesDe(fecha) {
        const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(fecha || ''));
        if (!m) return null;
        const ultimo = new Date(Date.UTC(Number(m[1]), Number(m[2]), 0)).getUTCDate();
        return {desde: m[1] + '-' + m[2] + '-01', hasta: m[1] + '-' + m[2] + '-' + String(ultimo).padStart(2, '0')};
    }

    /* Las cuentas distintas de las líneas de un expediente, en su orden (para enlazar su mayor). */
    function cuentasDe(expediente) {
        const vistas = {}, lista = [];
        ((expediente && expediente.lineas) || []).forEach(function (l) {
            if (l.cuenta && !vistas[l.cuenta.id]) { vistas[l.cuenta.id] = true; lista.push(l.cuenta); }
        });
        return lista;
    }

    /* Hoy en Ecuador (UTC−5, sin horario de verano) como `AAAA-MM-DD`: la fecha que propone el asiento nuevo. */
    function hoy(ahora) {
        const t = new Date((ahora === undefined ? Date.now() : ahora) - 5 * 3600000);
        return t.getUTCFullYear() + '-' + String(t.getUTCMonth() + 1).padStart(2, '0') + '-' + String(t.getUTCDate()).padStart(2, '0');
    }

    return {
        RUTAS: RUTAS, ESTADOS: ESTADOS, MARCAS: MARCAS, TIPOS: TIPOS, TERCEROS: TERCEROS,
        CONCEPTOS_TRIBUTARIOS: CONCEPTOS_TRIBUTARIOS, ORIGENES: ORIGENES, FILTROS: FILTROS, TODOS: TODOS,
        POR_PAGINA: POR_PAGINA, LIMITES: LIMITES, TEXTOS: TEXTOS,
        ruta: ruta, plural: plural, mes: mes,
        estadoDe: estadoDe, marcaDe: marcaDe, esManual: esManual, sinRespaldo: sinRespaldo, origenDe: origenDe,
        conceptoDe: conceptoDe, enlaceDe: enlaceDe,
        consultaDesde: consultaDesde, consultaDeLaBandeja: consultaDeLaBandeja, busquedaDe: busquedaDe,
        pendientesDeOtrosMeses: pendientesDeOtrosMeses, contadores: contadores, paginas: paginas,
        acciones: acciones, modo: modo, botones: botones,
        etiquetaDeCuenta: etiquetaDeCuenta, indiceDeCuentas: indiceDeCuentas, cuentaDe: cuentaDe,
        lineasDelEnvio: lineasDelEnvio, datosDelBorrador: datosDelBorrador, valoresDe: valoresDe,
        mismoContenido: mismoContenido, totalesEscritos: totalesEscritos,
        queHacerCon: queHacerCon, avisosPorCuenta: avisosPorCuenta, mesDe: mesDe, cuentasDe: cuentasDe, hoy: hoy
    };
}));
