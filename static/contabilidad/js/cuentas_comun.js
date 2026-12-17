/* Lógica sin DOM de las dos pantallas del plan de cuentas (recorrido contable, paquete U1): las rutas de la API que
   consumen, el árbol que se arma con la lista plana de GET cuentas/, qué filas se ven (plegadas, filtro y búsqueda),
   qué se envía en un alta y en un cambio, el cuerpo del mapeo de una importación, la revisión del archivo antes de
   subirlo y qué hacer con la respuesta de una subida rechazada. La usan cuentas.js y cuentas_importar.js
   (`window.FpCuentas`); con Node la prueba tests/frontend/cuentas.test.cjs.

   Aquí no hay ninguna regla del plan: las decide el servidor (core/contabilidad/cuentas.py e importar_cuentas.py). Lo que
   se calcula aquí es solo presentación o la forma del envío; ante la duda, se envía y el servidor responde. */
(function (global, fabrica) {
    'use strict';
    const modulo = fabrica();
    if (typeof module === 'object' && module && module.exports) {
        module.exports = modulo;
        return;
    }
    global.FpCuentas = modulo;
}(typeof window !== 'undefined' ? window : globalThis, function () {
    'use strict';

    // Rutas de la API (bajo /contabilidad/api/) que consumen las dos pantallas: C2 y C3 del contrato contable v9. Las
    // comprueba tests/test_pagina_cuentas.py contra las URL del servidor.
    const RUTAS = {
        cuentas: 'cuentas/',
        cuenta: 'cuentas/{id}/',
        clasificar: 'cuentas/clasificar/',
        importar: 'cuentas/importar/',
        lote: 'cuentas/importar/{id}/',
        mapeo: 'cuentas/importar/{id}/mapeo/',
        confirmar: 'cuentas/importar/{id}/confirmar/'
    };
    // Los datos que el mapeo de una importación asigna a una columna (importar_cuentas.CAMPOS).
    const CAMPOS_DEL_MAPEO = ['codigo', 'nombre', 'padre', 'tipo', 'clase'];
    const TIPOS = {grupo: 'Grupo', movimiento: 'Movimiento'};
    const ESTADOS_DE_FILA = {valida: 'Se creará', duplicada: 'Ya existe', error: 'Con error'};
    const MB = 1024 * 1024;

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

    /* Un texto como lo guarda el servidor: sin espacios al principio ni al final, ni repetidos. */
    function limpio(texto) {
        return String(texto === null || texto === undefined ? '' : texto).split(/\s+/).filter(Boolean).join(' ');
    }

    // ---------------------------------------------------------------- el árbol

    /* La lista de GET cuentas/ (en el orden natural de código que manda el servidor) como árbol: cada fila
       `{cuenta, nivel, antepasados: [ids, de la raíz hacia abajo], hijas: [ids], activasDebajo}` en orden de recorrido
       (cada cuenta debajo de su padre, las hermanas en el orden recibido). Una cuenta cuyo padre no está en la lista va
       en la raíz. Sin recursión y a prueba de ciclos: el servidor no los admite, pero un dato raro no cuelga la página. */
    function arbol(cuentas) {
        const lista = Array.isArray(cuentas) ? cuentas : [];
        const porId = new Map(lista.map(function (c) { return [c.id, c]; }));
        const hijas = new Map();
        const raices = [];
        lista.forEach(function (c) {
            if (c.padre_id !== null && c.padre_id !== undefined && porId.has(c.padre_id) && c.padre_id !== c.id) {
                if (!hijas.has(c.padre_id)) hijas.set(c.padre_id, []);
                hijas.get(c.padre_id).push(c);
            } else {
                raices.push(c);
            }
        });
        const filas = [];
        const vistas = new Set();
        function recorrer(desde) {
            const pila = [{cuenta: desde, nivel: 0, antepasados: []}];
            while (pila.length) {
                const actual = pila.pop();
                if (vistas.has(actual.cuenta.id)) continue;
                vistas.add(actual.cuenta.id);
                const propias = hijas.get(actual.cuenta.id) || [];
                filas.push({cuenta: actual.cuenta, nivel: actual.nivel, antepasados: actual.antepasados,
                    hijas: propias.map(function (h) { return h.id; }), activasDebajo: 0});
                const camino = actual.antepasados.concat([actual.cuenta.id]);
                for (let i = propias.length - 1; i >= 0; i--) {
                    pila.push({cuenta: propias[i], nivel: actual.nivel + 1, antepasados: camino});
                }
            }
        }
        raices.forEach(recorrer);
        lista.forEach(function (c) { if (!vistas.has(c.id)) recorrer(c); });   // solo si hubiera un ciclo
        const filaDe = new Map(filas.map(function (f) { return [f.cuenta.id, f]; }));
        filas.forEach(function (f) {
            if (!f.cuenta.activa) return;
            f.antepasados.forEach(function (id) { filaDe.get(id).activasDebajo++; });
        });
        return filas;
    }

    /* Los ids de `filas` que coinciden con el filtro, y todos sus antepasados (para que se vea dónde cuelgan):
       `activas` (las activas y las inactivas que tienen alguna activa debajo), `todas`, `sin_clase` (de movimiento,
       activas y sin clase: si una línea de la apertura va a una de ellas, la apertura no se envía a revisión),
       `inactivas`. `coincidencias`: los ids que coinciden con la búsqueda (`coincidencias()` con la respuesta de
       GET cuentas/?q=, sin los grupos que el servidor añade), o null si no se buscó. */
    function seleccion(filas, filtro, coincidencias) {
        const elegidas = new Set();
        filas.forEach(function (f) {
            const c = f.cuenta;
            if (coincidencias && !coincidencias.has(c.id)) return;
            let entra;
            if (filtro === 'todas') entra = true;
            else if (filtro === 'sin_clase') entra = c.tipo === 'movimiento' && c.activa && !c.clase;
            else if (filtro === 'inactivas') entra = !c.activa;
            else entra = c.activa || f.activasDebajo > 0;
            if (!entra) return;
            elegidas.add(c.id);
            f.antepasados.forEach(function (id) { elegidas.add(id); });
        });
        return elegidas;
    }

    /* Un texto para buscar como lo compara el servidor (cuentas._plano): sin espacios sobrantes, sin tildes ni otras
       marcas y sin distinguir mayúsculas. */
    function plano(texto) {
        return limpio(texto).normalize('NFKD').replace(/\p{M}/gu, '').toLowerCase();
    }

    /* Si la cuenta `c` coincide con la búsqueda `q` por su código o por su nombre, como en cuentas.listar. */
    function coincide(c, q) {
        const buscado = plano(q);
        return !!buscado && (plano(c.codigo).indexOf(buscado) !== -1 || plano(c.nombre).indexOf(buscado) !== -1);
    }

    /* Los ids de la respuesta de GET cuentas/?q= (`cuentas`) que coinciden con `q`, sin los grupos que el servidor añade
       para dibujar el árbol: las antepasadas de cada coincidencia, que llegan sin distinguir. Así una búsqueda que solo
       encuentra una cuenta inactiva no pinta con «Las activas» sus grupos como si coincidieran. Una cuenta de la que no
       cuelga ninguna otra de la respuesta coincide por fuerza (el servidor solo añade antepasadas): si la normalización
       de aquí y la del servidor difirieran en algún carácter raro, lo que se buscó no se esconde. */
    function coincidencias(cuentas, q) {
        const lista = Array.isArray(cuentas) ? cuentas : [];
        const padres = new Set(lista.map(function (c) { return c.padre_id; }));
        return new Set(lista.filter(function (c) { return !padres.has(c.id) || coincide(c, q); })
            .map(function (c) { return c.id; }));
    }

    /* Qué filas se pintan: las de `seleccion` cuyo antepasado no está plegado. Con una búsqueda o un filtro que no es el
       de siempre, se ve todo lo elegido aunque haya grupos plegados (lo que se busca no se esconde). */
    function visibles(filas, elegidas, plegadas, desplegarTodo) {
        return filas.filter(function (f) {
            if (!elegidas.has(f.cuenta.id)) return false;
            if (desplegarTodo) return true;
            return !f.antepasados.some(function (id) { return plegadas.has(id); });
        }).map(function (f) { return f.cuenta.id; });
    }

    /* Los grupos que se pliegan al abrir la página: los de nivel 1 o más (se ven las raíces y sus hijas). Con 5 000
       cuentas el árbol no abre entero. */
    function plegadasAlEmpezar(filas) {
        return new Set(filas.filter(function (f) { return f.nivel >= 1 && f.hijas.length; })
            .map(function (f) { return f.cuenta.id; }));
    }

    /* Cifras del plan para la cabecera. */
    function resumen(cuentas) {
        const r = {total: 0, grupos: 0, movimiento: 0, sin_clase: 0, inactivas: 0};
        (cuentas || []).forEach(function (c) {
            r.total++;
            if (!c.activa) r.inactivas++;
            if (c.tipo === 'grupo') r.grupos++;
            else {
                r.movimiento++;
                if (c.activa && !c.clase) r.sin_clase++;
            }
        });
        return r;
    }

    /* Los grupos que pueden ser padre de `editadaId` (null en un alta): todos los grupos menos ella misma y lo que cuelga
       de ella (sería un ciclo). El servidor lo vuelve a comprobar. */
    function opcionesDePadre(cuentas, editadaId) {
        const lista = cuentas || [];
        const excluidas = new Set();
        if (editadaId !== null && editadaId !== undefined) {
            excluidas.add(editadaId);
            let creciendo = true;
            while (creciendo) {
                creciendo = false;
                lista.forEach(function (c) {
                    if (!excluidas.has(c.id) && excluidas.has(c.padre_id)) {
                        excluidas.add(c.id);
                        creciendo = true;
                    }
                });
            }
        }
        return lista.filter(function (c) { return c.tipo === 'grupo' && !excluidas.has(c.id); });
    }

    // ---------------------------------------------------------------- los envíos del plan

    function padreElegido(valor) {
        if (valor === '' || valor === null || valor === undefined) return null;
        const n = Number(valor);
        return Number.isInteger(n) && n > 0 ? n : valor;   // lo que no sea un id lo rechaza el servidor
    }

    /* El cuerpo de POST cuentas/ con lo que se escribió (`valores`: los campos del formulario). El código va como se
       escribió, sin tocarlo: el servidor lo limpia y lo valida. */
    function datosDelAlta(valores) {
        return {codigo: String(valores.codigo || ''), nombre: String(valores.nombre || ''), tipo: valores.tipo || '',
            padre_id: padreElegido(valores.padre_id)};
    }

    /* POST cuentas/ no recibe la clase ni el auxiliar (C2): si se eligieron en el alta, van después en un PATCH con la
       versión de la cuenta creada. Solo lo que no está vacío; el auxiliar, solo en una cuenta de movimiento. */
    function clasificacionDelAlta(valores) {
        const datos = {};
        if (valores.clase) datos.clase = valores.clase;
        if (valores.auxiliar && valores.tipo === 'movimiento') datos.auxiliar = valores.auxiliar;
        return datos;
    }

    /* Lo que cambia de `cuenta` con lo escrito en el formulario: solo los campos distintos, como los compara el servidor
       (el nombre sin espacios sobrantes, el padre por id, `activa` booleano). Un grupo no lleva auxiliar: al pasar una
       cuenta a grupo, el auxiliar va vacío en el mismo envío. El `motivo` (opcional, trazabilidad del auxiliar después de
       confirmar la apertura, P8) solo acompaña a un cambio de auxiliar. */
    function cambios(cuenta, valores) {
        const datos = {};
        if ('nombre' in valores && limpio(valores.nombre) !== cuenta.nombre) datos.nombre = valores.nombre;
        if ('tipo' in valores && valores.tipo !== cuenta.tipo) datos.tipo = valores.tipo;
        if ('padre_id' in valores) {
            const padre = padreElegido(valores.padre_id);
            if (padre !== cuenta.padre_id) datos.padre_id = padre;
        }
        if ('clase' in valores && (valores.clase || '') !== (cuenta.clase || '')) datos.clase = valores.clase || '';
        const tipo = datos.tipo || cuenta.tipo;
        const auxiliar = tipo === 'grupo' ? '' : (valores.auxiliar === undefined ? cuenta.auxiliar : valores.auxiliar) || '';
        if (auxiliar !== (cuenta.auxiliar || '')) datos.auxiliar = auxiliar;
        if ('activa' in valores && !!valores.activa !== cuenta.activa) datos.activa = !!valores.activa;
        if ('auxiliar' in datos && limpio(valores.motivo)) datos.motivo = valores.motivo;
        return datos;
    }

    // ---------------------------------------------------------------- la importación

    /* El cuerpo de POST cuentas/importar/<id>/mapeo/: cada dato con su encabezado o null (sin columna). */
    function cuerpoDelMapeo(valores) {
        const datos = {};
        CAMPOS_DEL_MAPEO.forEach(function (campo) {
            const valor = valores && valores[campo];
            datos[campo] = valor ? String(valor) : null;
        });
        return datos;
    }

    /* Si lo elegido en los select de las columnas (`valores`: {dato: encabezado, o '' sin columna}) no es el mapeo con
       que el servidor calculó la vista previa (`lote.columnas`): la confirmación usa el mapeo guardado, no el que se ve,
       así que con un cambio sin aplicar no se confirma. Un encabezado guardado que el archivo no trae cuenta como «sin
       columna», como en importar_cuentas.vista_previa. */
    function mapeoPendiente(lote, valores) {
        const columnas = (lote && lote.columnas) || {}, encabezados = (lote && lote.encabezados) || [];
        const elegidos = valores || {};
        return CAMPOS_DEL_MAPEO.some(function (campo) {
            const guardada = encabezados.indexOf(columnas[campo]) !== -1 ? columnas[campo] : null;
            return (elegidos[campo] || null) !== guardada;
        });
    }

    /* La frase sobre el archivo en el paso de las columnas. Sin las columnas obligatorias el servidor no revisa ninguna
       fila (la vista previa llega sin filas aunque el archivo las traiga): no se dice «0 filas leídas», se pide elegirlas. */
    function textoDelArchivo(lote) {
        const archivo = 'Archivo «' + lote.archivo + '»';
        if (((lote.resumen || {}).faltan_columnas || []).length) return archivo + '. Elige qué columna trae cada dato y aplica.';
        const n = (lote.filas || []).length;
        return archivo + ' · ' + (n === 1 ? '1 fila leída' : n + ' filas leídas')
            + '. Si una columna no es la que corresponde, elige otra y aplica.';
    }

    /* Lo que se comprueba antes de subir: solo el peso (`limite`: `fp.pagina.limites.tabla`). Un archivo de más de lo que
       admite la importación no se envía (el servidor lo rechazaría, y uno de más de 10 MB ni llega: nginx responde un 413
       en HTML). Sin archivo, o con cualquier otra duda (el tipo se reconoce por el contenido, no por el nombre), decide
       el servidor. Devuelve el texto del error, o null. */
    function revisarArchivo(archivo, limite) {
        if (!archivo || !limite || !limite.bytes) return null;
        if (archivo.size > limite.bytes) {
            return 'El archivo pesa ' + tamano(archivo.size) + ' y la importación admite hasta ' + Math.floor(limite.bytes / MB)
                + ' MB: deja solo la hoja del plan de cuentas o divídelo.';
        }
        return null;
    }

    function tamano(bytes) {
        if (bytes >= MB) return (Math.round(bytes / (MB / 10)) / 10).toString().replace('.', ',') + ' MB';
        if (bytes >= 1024) return Math.round(bytes / 1024) + ' KB';
        return bytes + ' bytes';
    }

    /* Los errores que se pintan junto al campo del archivo cuando la subida no se aceptó (`respuesta`: la de
       FpContable.subir), o null si la negativa no es del archivo. El servidor pone el texto en `errores.archivo` (P9);
       un 413 de nginx (HTML, sin JSON) es también del archivo; y un 400 del archivo de un servidor anterior a P9 (solo
       `error`) también se pinta ahí. El formulario no se toca: se conserva lo elegido. */
    function erroresDelArchivo(respuesta) {
        if (!respuesta || respuesta.ok) return null;
        const errores = respuesta.errores || {};
        if (errores.archivo) return errores;
        if (respuesta.tipo === 'grande') return {archivo: [respuesta.texto]};
        if (respuesta.estado === 400 && ['formato', 'archivo_grande', 'demasiadas_filas'].indexOf(respuesta.codigo) !== -1) {
            return {archivo: [respuesta.texto]};
        }
        return null;
    }

    /* Las filas de la vista previa que se ven con el filtro (`todas`, o un estado: `error`, `duplicada`, `valida`). */
    function filasDe(lote, filtro) {
        const filas = (lote && lote.filas) || [];
        if (!filtro || filtro === 'todas') return filas;
        return filas.filter(function (f) { return f.estado === filtro; });
    }

    /* El filtro con que se abre la vista previa: las filas con error primero, si las hay. */
    function filtroInicial(lote) {
        const r = (lote && lote.resumen) || {};
        return r.con_error ? 'error' : 'todas';
    }

    /* Si el lote se puede confirmar ya, y por qué no. */
    function confirmable(lote) {
        if (!lote || lote.estado !== 'vista_previa') return {puede: false, texto: ''};
        const r = lote.resumen || {};
        if ((r.faltan_columnas || []).length) return {puede: false, texto: r.texto || ''};
        if (r.con_error) {
            return {puede: false, texto: 'Hay ' + plural(r.con_error, 'fila con error', 'filas con error')
                + ': corrige el archivo (o las columnas elegidas) y vuelve a subirlo. Con una sola fila con error no se crea '
                + 'ninguna cuenta.'};
        }
        if (!r.validas && !r.duplicadas) return {puede: false, texto: 'El archivo no trae ninguna cuenta que importar.'};
        return {puede: true, texto: ''};
    }

    function textoDelBoton(lote) {
        const r = (lote && lote.resumen) || {};
        return r.validas ? 'Crear ' + plural(r.validas, 'cuenta', 'cuentas') : 'Confirmar la importación';
    }

    /* El resultado de un lote confirmado, en una frase. */
    function textoDelResultado(lote) {
        const creadas = lote.creadas || 0, actualizadas = lote.actualizadas || 0, omitidas = lote.omitidas || 0;
        const partes = [creadas === 1 ? 'Se creó 1 cuenta' : 'Se crearon ' + creadas + ' cuentas'];
        if (actualizadas) partes.push('se actualizó el nombre de ' + plural(actualizadas, 'cuenta', 'cuentas'));
        if (omitidas) partes.push(omitidas === 1 ? 'se omitió 1 que ya existía' : 'se omitieron ' + omitidas + ' que ya existían');
        const ultima = partes.length > 1 ? ' y ' + partes.pop() : '';
        return partes.join(', ') + ultima + '.';
    }

    return {
        RUTAS: RUTAS, CAMPOS_DEL_MAPEO: CAMPOS_DEL_MAPEO, TIPOS: TIPOS, ESTADOS_DE_FILA: ESTADOS_DE_FILA,
        ruta: ruta, plural: plural, limpio: limpio, plano: plano, coincide: coincide, coincidencias: coincidencias,
        arbol: arbol, seleccion: seleccion, visibles: visibles, plegadasAlEmpezar: plegadasAlEmpezar, resumen: resumen,
        opcionesDePadre: opcionesDePadre, datosDelAlta: datosDelAlta, clasificacionDelAlta: clasificacionDelAlta,
        cambios: cambios,
        cuerpoDelMapeo: cuerpoDelMapeo, mapeoPendiente: mapeoPendiente, textoDelArchivo: textoDelArchivo,
        revisarArchivo: revisarArchivo, tamano: tamano, erroresDelArchivo: erroresDelArchivo,
        filasDe: filasDe, filtroInicial: filtroInicial, confirmable: confirmable, textoDelBoton: textoDelBoton,
        textoDelResultado: textoDelResultado
    };
}));
