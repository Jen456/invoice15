/* Lógica sin DOM de las pantallas «Libro mayor» y «Balance de comprobación» (recorrido contable, paquete U5): las rutas
   de la API que consumen (las de P5, core/contabilidad/vistas_mayor.py), la consulta (desde la URL y desde el
   formulario), el saldo inicial de la apertura y su frase, el lado de un saldo, las filas del balance y su cuadre. La usan
   mayor.js y balance.js (`window.FpMayor`); con Node la prueba tests/frontend/mayor.test.cjs.

   Aquí no hay ninguna regla del libro: las decide el servidor. Lo que se calcula es presentación (la frase de la
   apertura, la sangría, qué columnas se ven) o la forma de la consulta. Los importes son texto con dos decimales y se
   restan en centavos enteros (BigInt), nunca con coma flotante. */
(function (global, fabrica) {
    'use strict';
    const modulo = fabrica();
    if (typeof module === 'object' && module && module.exports) {
        module.exports = modulo;
        return;
    }
    global.FpMayor = modulo;
}(typeof window !== 'undefined' ? window : globalThis, function () {
    'use strict';

    // Rutas de la API (bajo /contabilidad/api/): las comprueba tests/test_pagina_mayor.py contra las URL del servidor.
    const RUTAS = {
        mayor: 'mayor/',
        balance: 'balance/',
        cuentas: 'cuentas/'
    };
    // Lo que el mayor y el balance leen de la URL de la página (y nada más: la empresa la pone el cliente común). Los
    // enlaces que llegan aquí los arman el diario, la ficha del asiento, el asistente de apertura y el balance.
    const FILTROS_MAYOR = ['cuenta', 'desde', 'hasta', 'tercero_tipo', 'tercero_id', 'tercero_identificacion', 'pagina'];
    const FILTROS_BALANCE = ['desde', 'hasta', 'nivel', 'solo_con_saldo'];
    // Los de core/contabilidad/modelos_libro.py (TIPOS_TERCERO), sin el vacío.
    const TERCEROS = {cliente: 'Cliente', proveedor: 'Proveedor', otro: 'Otro'};
    // Los de core/contabilidad/modelos_libro.py (TIPOS_ASIENTO), en su orden.
    const TIPOS = {apertura: 'Apertura', origen: 'De un documento', manual: 'Manual', ajuste: 'Ajuste', reverso: 'Reverso',
        cierre: 'Cierre', historico: 'Histórico'};
    // `asiento.estado` de un movimiento (mayor._estado): el vigente no lleva marca.
    const ESTADOS = {reversado: 'Reversado', reverso: 'Reverso'};
    // Lo que dice el origen de un asiento, por su tipo. Uno que no esté aquí se muestra con su código.
    const ORIGENES = {apertura: 'Apertura contable', aplicacion_auxiliar: 'Cobro o pago de la cartera inicial'};
    // Movimientos por página del mayor (la API admite de 1 a 500).
    const POR_PAGINA = 100;
    const IMPORTE = /^(-?)(\d+)\.(\d{2})$/;
    const ISO = /^\d{4}-\d{2}-\d{2}$/;

    function ruta(nombre) {
        const destino = RUTAS[nombre];
        if (!destino) throw new Error('Ruta desconocida: ' + nombre);
        return destino;
    }

    function plural(n, uno, varios) {
        return n + ' ' + (n === 1 ? uno : varios);
    }

    // ---------------------------------------------------------------- importes (centavos enteros)

    /* «-1234.50» → -123450n; null si no es un importe del servidor. */
    function centavos(valor) {
        const m = IMPORTE.exec(String(valor === null || valor === undefined ? '' : valor).trim());
        if (!m) return null;
        const n = BigInt(m[2]) * 100n + BigInt(m[3]);
        return m[1] ? -n : n;
    }

    /* -123450n → «-1234.50» (la forma de los importes del servidor). */
    function texto(n) {
        const negativo = n < 0n;
        const absoluto = negativo ? -n : n;
        const resto = String(absoluto % 100n).padStart(2, '0');
        return (negativo ? '-' : '') + String(absoluto / 100n) + '.' + resto;
    }

    /* a − b, con dos importes del servidor; null si alguno no lo es. */
    function restar(a, b) {
        const x = centavos(a), y = centavos(b);
        return x === null || y === null ? null : texto(x - y);
    }

    function esCero(valor) {
        const n = centavos(valor);
        return n !== null && n === 0n;
    }

    /* El valor absoluto de un importe del servidor («-6500.00» → «6500.00»); null si no es un importe. */
    function absoluto(valor) {
        const n = centavos(valor);
        return n === null ? null : texto(n < 0n ? -n : n);
    }

    /* Un saldo con signo como se lee: el importe sin signo y su lado («6.500,00 acreedor»; «0,00» sin lado). `formato`:
       el de FpContable. */
    function conLado(valor, formato) {
        const a = absoluto(valor);
        if (a === null) return formato && formato.importe ? formato.importe(valor) : String(valor);
        const escrito = formato && formato.importe ? formato.importe(a) : a;
        return lado(valor) ? escrito + ' ' + lado(valor) : escrito;
    }

    /* El lado de un saldo con signo (positivo = deudor, negativo = acreedor): 'deudor', 'acreedor' o '' si es cero o
       desconocido. */
    function lado(valor) {
        const n = centavos(valor);
        if (n === null || n === 0n) return '';
        return n > 0n ? 'deudor' : 'acreedor';
    }

    // ---------------------------------------------------------------- la consulta

    /* Los filtros que trae la URL de la página (`location.search`), solo los de `filtros`, sin vacíos. Con
       URLSearchParams, que no lanza: un «%» suelto queda como texto y, si llega a la API, vuelve como error de su campo. */
    function consultaDesde(busqueda, filtros) {
        const consulta = {};
        new URLSearchParams(String(busqueda || '')).forEach(function (valor, clave) {
            if (filtros.indexOf(clave) !== -1 && valor.trim()) consulta[clave] = valor.trim();
        });
        return consulta;
    }

    /* La consulta de GET mayor/ con lo que tiene el formulario (`{cuenta, desde, hasta, tercero_tipo,
       tercero_identificacion}`), el id del tercero que traía la URL (no se escribe en el formulario) y la página. */
    function consultaDelMayor(valores, extra, pagina) {
        const consulta = {};
        ['cuenta', 'desde', 'hasta', 'tercero_tipo', 'tercero_identificacion'].forEach(function (campo) {
            const valor = String((valores && valores[campo]) || '').trim();
            if (valor) consulta[campo] = valor;
        });
        if (extra && extra.tercero_id && consulta.tercero_tipo) consulta.tercero_id = String(extra.tercero_id);
        if (pagina && Number(pagina) > 1) consulta.pagina = String(pagina);
        consulta.por_pagina = String(POR_PAGINA);
        return consulta;
    }

    /* La consulta de GET balance/ con lo que tiene el formulario (`{desde, hasta, nivel, solo_con_saldo: bool}`). */
    function consultaDelBalance(valores) {
        const consulta = {};
        ['desde', 'hasta', 'nivel'].forEach(function (campo) {
            const valor = String((valores && valores[campo]) || '').trim();
            if (valor) consulta[campo] = valor;
        });
        if (valores && valores.solo_con_saldo) consulta.solo_con_saldo = '1';
        return consulta;
    }

    /* La consulta que queda en la URL de la página (sin `por_pagina`): así un enlace o «atrás» vuelve a lo mismo. */
    function busquedaDe(consulta, filtros) {
        const partes = filtros.filter(function (c) { return consulta[c]; }).map(function (c) {
            return encodeURIComponent(c) + '=' + encodeURIComponent(consulta[c]);
        });
        return partes.length ? '?' + partes.join('&') : '';
    }

    /* La consulta del mayor de una cuenta en el rango de un reporte (el enlace del balance). */
    function enlaceDelMayor(cuentaId, desde, hasta) {
        return {cuenta: String(cuentaId), desde: desde || null, hasta: hasta || null};
    }

    // ---------------------------------------------------------------- el mayor

    /* El saldo inicial que la apertura puso en la cuenta: `apertura.debe − apertura.haber`, nunca `debe` solo (con una
       apertura sustituida, `debe` suma las dos aperturas y `haber` lleva el reverso de la primera). */
    function saldoInicialDeLaApertura(datos) {
        const a = datos && datos.apertura;
        return a ? restar(a.debe, a.haber) : null;
    }

    /* La frase de la apertura del mayor, o null si no va ninguna: `{codigo, importe, texto}` con `codigo`
       `en_rango` (la línea de la apertura está entre los movimientos), `en_saldo_anterior` (el corte es anterior al
       rango: ya está en el saldo anterior) o `sin_saldo` (la apertura no puso nada en esta cuenta). Sin frase: sin
       inicio contable (`fecha_corte` null), con el corte posterior al rango o con filtro de tercero (el asiento de
       apertura no lleva tercero: en su lugar va el aviso `tercero_sin_apertura` de `avisos[]`). `importe` es el saldo con
       signo; `formato` (el de FpContable) lo escribe como se lee. */
    function fraseDeLaApertura(datos, formato) {
        if (!datos || datos.tercero || !datos.apertura) return null;
        const corte = datos.fecha_corte;
        if (!corte || !ISO.test(corte) || corte > datos.hasta) return null;
        const importe = saldoInicialDeLaApertura(datos);
        if (importe === null) return null;
        const escrito = conLado(importe, formato);
        const fecha = formato && formato.fecha ? formato.fecha(corte) : corte;
        if (esCero(datos.apertura.debe) && esCero(datos.apertura.haber)) {
            return {codigo: 'sin_saldo', importe: importe,
                texto: 'La apertura al ' + fecha + ' no trae saldo inicial para esta cuenta.'};
        }
        if (datos.apertura.en_rango) {
            return {codigo: 'en_rango', importe: importe,
                texto: 'Saldo inicial de la apertura al ' + fecha + ': ' + escrito + ' (su línea está entre los movimientos).'};
        }
        if (corte < datos.desde) {
            return {codigo: 'en_saldo_anterior', importe: importe,
                texto: 'Saldo inicial de la apertura al ' + fecha + ': ' + escrito + ' (incluido en el saldo anterior).'};
        }
        return null;
    }

    /* Los avisos del mayor (`avisos[]`, p. ej. `tercero_sin_apertura`), con su texto tal cual. */
    function avisos(datos) {
        return ((datos && datos.avisos) || []).map(function (a) { return {codigo: a.codigo, texto: a.texto}; });
    }

    /* El tercero de una línea del mayor, como texto. */
    function tercero(movimiento) {
        const t = movimiento && movimiento.tercero;
        if (!t) return '';
        return [t.nombre, t.identificacion].filter(Boolean).join(' · ');
    }

    function documento(movimiento) {
        const d = movimiento && movimiento.documento;
        if (!d) return '';
        return (d.tipo === 'auxiliar_apertura' ? 'Documento de la cartera inicial' : 'Documento') + (d.numero ? ' ' + d.numero : '');
    }

    /* El tipo y el origen del asiento de un movimiento, como texto («Manual», «Reverso · Cobro o pago de la cartera
       inicial»). */
    function textoDelAsiento(movimiento) {
        const a = (movimiento && movimiento.asiento) || {};
        const o = movimiento && movimiento.origen;
        return [TIPOS[a.tipo] || a.tipo, o ? (ORIGENES[o.tipo] || o.tipo) : ''].filter(Boolean).join(' · ');
    }

    /* La marca del estado del asiento de un movimiento (`reversado`, `reverso`) o null si está vigente. */
    function marcaDelAsiento(movimiento) {
        const estado = movimiento && movimiento.asiento && movimiento.asiento.estado;
        return ESTADOS[estado] ? {estado: estado, texto: ESTADOS[estado]} : null;
    }

    /* El saldo con el que empieza una página del mayor: el anterior en la primera; en las siguientes, el de antes del
       primer movimiento de la página (su saldo corrido menos su debe más su haber). null sin movimientos. */
    function saldoDeEntrada(datos) {
        const p = (datos && datos.paginacion) || {pagina: 1};
        if (!datos || p.pagina <= 1) return datos ? datos.saldo_anterior : null;
        const primero = (datos.movimientos || [])[0];
        if (!primero) return null;
        const s = centavos(primero.saldo), d = centavos(primero.debe), h = centavos(primero.haber);
        return s === null || d === null || h === null ? null : texto(s - d + h);
    }

    /* El filtro de tercero que respondió la API, como texto («Cliente 0900000001»), o ''. */
    function textoDelTercero(filtro) {
        if (!filtro) return '';
        return [TERCEROS[filtro.tipo] || filtro.tipo, filtro.identificacion, filtro.id ? 'n.º ' + filtro.id : '']
            .filter(Boolean).join(' ');
    }

    /* La paginación del mayor, para los botones: `{pagina, paginas, anterior, siguiente, texto}`. Más allá de la última
       página, «anterior» lleva a la última. */
    function paginas(paginacion) {
        const p = paginacion || {pagina: 1, paginas: 1, total: 0};
        return {pagina: p.pagina, paginas: p.paginas, anterior: p.pagina > 1 ? Math.min(p.pagina - 1, p.paginas) : null,
            siguiente: p.pagina < p.paginas ? p.pagina + 1 : null,
            texto: 'Página ' + p.pagina + ' de ' + p.paginas + ' · ' + plural(p.total || 0, 'movimiento', 'movimientos')};
    }

    // Causas de provisionalidad que se resuelven en una página del recorrido (reportes.py): la pantalla enlaza allí.
    const CAUSA_EN_PAGINA = {inicio_sin_configurar: 'apertura', apertura_sin_confirmar: 'apertura',
        saldo_anterior_sin_confirmar: 'apertura', pendientes_de_confirmar: 'asientos',
        aplicaciones_sin_contabilizar: 'cartera'};

    /* Las causas de un reporte provisional (`causas_detalle`), con la página donde se resuelven si existe:
       `[{codigo, texto, cantidad, pagina | null}]`. Provisional es un aviso, no un error. */
    function causas(datos) {
        return ((datos && datos.causas_detalle) || []).map(function (c) {
            return {codigo: c.codigo, texto: c.texto, cantidad: c.cantidad === undefined ? null : c.cantidad,
                pagina: CAUSA_EN_PAGINA[c.codigo] || null};
        });
    }

    // ---------------------------------------------------------------- el balance

    const COLUMNAS_DE_APERTURA = ['apertura_debe', 'apertura_haber'];

    /* Las columnas de la apertura se ven solo si alguna fila (o el total) tiene importe en ellas: si el corte no cae en el
       rango, la apertura está en el saldo anterior. */
    function conApertura(datos) {
        const filas = (datos && datos.filas) || [];
        const totales = (datos && datos.totales) || {};
        return COLUMNAS_DE_APERTURA.some(function (c) {
            return (totales[c] && !esCero(totales[c])) || filas.some(function (f) { return f[c] && !esCero(f[c]); });
        });
    }

    /* Una fila del balance para pintar: la cuenta, su sangría (nivel − 1), si es de grupo, el lado de su saldo anterior y
       la consulta del mayor de la cuenta en el mismo rango (solo las de movimiento). */
    function filaDelBalance(fila, datos) {
        const cuenta = fila.cuenta;
        return {cuenta: cuenta, sangria: Math.max(0, (cuenta.nivel || 1) - 1), grupo: cuenta.tipo === 'grupo',
            activa: cuenta.activa !== false, anterior: fila.saldo_anterior, ladoAnterior: lado(fila.saldo_anterior),
            mayor: cuenta.tipo === 'movimiento' ? enlaceDelMayor(cuenta.id, datos.desde, datos.hasta) : null};
    }

    /* El cuadre del balance, con lo que cuadra y lo que no, a partir de `totales` y `cuadra` de la API. `cuadra` lo decide
       el servidor; aquí solo se dice por qué partes. `formato` (el de FpContable) escribe los importes como se leen. */
    function cuadre(datos, formato) {
        const t = (datos && datos.totales) || {};
        const escribir = function (v) { return v === null ? 'pendiente' : formato && formato.importe ? formato.importe(v) : v; };
        function suma(a, b) {
            const x = centavos(a), y = centavos(b);
            return x === null || y === null ? null : texto(x + y);
        }
        const debe = suma(t.apertura_debe, t.debe), haber = suma(t.apertura_haber, t.haber);
        const partes = [
            {codigo: 'movimientos', ok: debe !== null && debe === haber,
                texto: 'Debe y haber del rango, con la apertura: ' + escribir(debe) + ' y ' + escribir(haber) + '.'},
            {codigo: 'anteriores', ok: centavos(t.saldo_anterior_deudor) !== null
                && centavos(t.saldo_anterior_deudor) === centavos(t.saldo_anterior_acreedor),
            texto: 'Saldos anteriores, deudores y acreedores: ' + escribir(t.saldo_anterior_deudor === undefined ? null
                : t.saldo_anterior_deudor) + ' y ' + escribir(t.saldo_anterior_acreedor === undefined ? null : t.saldo_anterior_acreedor) + '.'},
            {codigo: 'finales', ok: centavos(t.saldo_deudor) !== null && centavos(t.saldo_deudor) === centavos(t.saldo_acreedor),
                texto: 'Saldos finales, deudores y acreedores: ' + escribir(t.saldo_deudor === undefined ? null : t.saldo_deudor)
                    + ' y ' + escribir(t.saldo_acreedor === undefined ? null : t.saldo_acreedor) + '.'}
        ];
        const cuadra = !!(datos && datos.cuadra);
        return {cuadra: cuadra, partes: partes,
            texto: cuadra
                ? 'El balance cuadra: el debe del rango iguala al haber y los saldos deudores, a los acreedores (los anteriores y los finales). Es una comprobación del libro: no quiere decir que todo esté contabilizado.'
                : 'El balance no cuadra: revisa ' + partes.filter(function (p) { return !p.ok; }).map(function (p) {
                    return {movimientos: 'el debe y el haber del rango', anteriores: 'los saldos anteriores',
                        finales: 'los saldos finales'}[p.codigo];
                }).join(', ') + '.'};
    }

    /* Los niveles que ofrece el selector: 1 … `niveles` (la profundidad del plan que dice la API). */
    function niveles(datos) {
        const n = Math.max(0, Math.min(99, Number((datos && datos.niveles) || 0)));
        const lista = [];
        for (let i = 1; i <= n; i++) lista.push(i);
        return lista;
    }

    return {
        RUTAS: RUTAS, FILTROS_MAYOR: FILTROS_MAYOR, FILTROS_BALANCE: FILTROS_BALANCE, TERCEROS: TERCEROS, TIPOS: TIPOS,
        ESTADOS: ESTADOS, ORIGENES: ORIGENES, POR_PAGINA: POR_PAGINA,
        ruta: ruta, plural: plural, centavos: centavos, texto: texto, restar: restar, esCero: esCero, lado: lado,
        absoluto: absoluto, conLado: conLado,
        consultaDesde: consultaDesde, consultaDelMayor: consultaDelMayor, consultaDelBalance: consultaDelBalance,
        busquedaDe: busquedaDe, enlaceDelMayor: enlaceDelMayor,
        saldoInicialDeLaApertura: saldoInicialDeLaApertura, fraseDeLaApertura: fraseDeLaApertura, avisos: avisos,
        tercero: tercero, documento: documento, textoDelAsiento: textoDelAsiento, marcaDelAsiento: marcaDelAsiento,
        saldoDeEntrada: saldoDeEntrada, textoDelTercero: textoDelTercero, paginas: paginas, causas: causas,
        conApertura: conApertura, filaDelBalance: filaDelBalance, cuadre: cuadre, niveles: niveles
    };
}));
