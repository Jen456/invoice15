/* Libro mayor y balance de comprobación (paquete U5): la lógica sin DOM (static/contabilidad/js/mayor_comun.js) y las
   pantallas (mayor.js, balance.js) cargadas sobre su plantilla de verdad con un `fetch` de mentira
   (tests/frontend/pantallas_u5.cjs). `node --test tests/frontend/`. Las respuestas son las de la API de P5
   (interfaz-pendiente/P5.md), recortadas, con datos ficticios. */
const {test} = require('node:test');
const assert = require('node:assert/strict');
const M = require('../../static/contabilidad/js/mayor_comun.js');
const {pantalla, sinPendientes, escribir, C} = require('./pantallas_u5.cjs');
const F = C.formato;

const CUENTAS = [
    {id: 1, codigo: '1', nombre: 'ACTIVO', tipo: 'grupo', activa: true},
    {id: 3, codigo: '1.1.02', nombre: 'Bancos', tipo: 'movimiento', activa: true},
    {id: 4, codigo: '1.1.03', nombre: 'Clientes', tipo: 'movimiento', activa: true},
    {id: 9, codigo: '1.1.09', nombre: 'Caja antigua', tipo: 'movimiento', activa: false}];

function mayorDe(extra = {}) {
    return {cuenta: {id: 3, codigo: '1.1.02', nombre: 'Bancos', clase: 'activo', auxiliar: 'banco', activa: true},
        desde: '2026-01-01', hasta: '2026-01-31', tercero: null, fecha_corte: '2025-12-31', saldo_anterior: '5000.00',
        apertura: {debe: '5000.00', haber: '0.00', en_rango: false},
        movimientos: [
            {fecha: '2026-01-10', asiento: {id: 2, numero: '2026-000001', tipo: 'origen', estado: 'vigente'}, linea: 1,
                concepto: 'Cobro de saldo inicial', origen: {tipo: 'aplicacion_auxiliar', id: 1, evento: 'registro', numero: null, url: null},
                tercero: null, documento: null, debe: '500.00', haber: '0.00', saldo: '5500.00'},
            {fecha: '2026-01-15', asiento: {id: 3, numero: '2026-000002', tipo: 'manual', estado: 'reversado'}, linea: 1,
                concepto: 'Aporte de capital', origen: null, tercero: null, documento: null, debe: '100.00', haber: '0.00', saldo: '5600.00'}],
        totales: {debe: '600.00', haber: '0.00'}, saldo_final: '5600.00', avisos: [], provisional: true,
        causas: ['Los documentos de la operación todavía no se contabilizan.'],
        causas_detalle: [{codigo: 'motor_pendiente', texto: 'Los documentos de la operación todavía no se contabilizan.'}],
        paginacion: {pagina: 1, por_pagina: 100, total: 2, paginas: 1}, ...extra};
}

function fila(id, codigo, nombre, tipo, nivel, importes = {}) {
    return {cuenta: {id, codigo, nombre, tipo, nivel, clase: 'activo', padre_id: null, activa: true}, saldo_anterior: '0.00',
        apertura_debe: '0.00', apertura_haber: '0.00', debe: '0.00', haber: '0.00', saldo_deudor: '0.00', saldo_acreedor: '0.00',
        ...importes};
}

function balanceDe(extra = {}) {
    return {desde: '2026-01-01', hasta: '2026-01-31', nivel: null, niveles: 2, solo_con_saldo: false, fecha_corte: '2025-12-31',
        filas: [fila(1, '1', 'ACTIVO', 'grupo', 1, {saldo_anterior: '5000.00', debe: '100.00', saldo_deudor: '5100.00'}),
            fila(3, '1.1.02', 'Bancos', 'movimiento', 2, {saldo_anterior: '5000.00', debe: '100.00', saldo_deudor: '5100.00'}),
            fila(11, '3.1.01', 'Capital social', 'movimiento', 2, {saldo_anterior: '-5000.00', haber: '100.00', saldo_acreedor: '5100.00'})],
        totales: {saldo_anterior_deudor: '5000.00', saldo_anterior_acreedor: '5000.00', apertura_debe: '0.00', apertura_haber: '0.00',
            debe: '100.00', haber: '100.00', saldo_deudor: '5100.00', saldo_acreedor: '5100.00'},
        cuadra: true, provisional: true, causas: [],
        causas_detalle: [{codigo: 'pendientes_de_confirmar', texto: 'Hay asientos en borrador sin confirmar en el rango: todavía no están en el libro.', cantidad: 1},
            {codigo: 'motor_pendiente', texto: 'Los documentos de la operación todavía no se contabilizan.'}], ...extra};
}

// ---------------------------------------------------------------- lógica sin DOM

test('las rutas son las de P5 y la del plan de cuentas', () => {
    assert.equal(M.ruta('mayor'), 'mayor/');
    assert.equal(M.ruta('balance'), 'balance/');
    assert.equal(M.ruta('cuentas'), 'cuentas/');
    assert.throws(() => M.ruta('exportar'), /Ruta desconocida/);
});

test('importes en centavos enteros, sin coma flotante', () => {
    assert.equal(M.restar('10200.00', '5000.00'), '5200.00');
    assert.equal(M.restar('0.10', '0.30'), '-0.20');
    assert.equal(M.restar('99999999999999.99', '0.01'), '99999999999999.98');
    assert.equal(M.restar('x', '1.00'), null);
    assert.equal(M.lado('5.00'), 'deudor');
    assert.equal(M.lado('-0.01'), 'acreedor');
    assert.equal(M.lado('0.00'), '');
    assert.equal(M.lado(null), '');
    assert.equal(M.conLado('-6500.00', F), '6.500,00 acreedor');
    assert.equal(M.conLado('0.00', F), '0,00');
});

test('el saldo inicial de la apertura es debe − haber, nunca el debe solo', () => {
    const sustituida = mayorDe({apertura: {debe: '10200.00', haber: '5000.00', en_rango: false}, saldo_anterior: '5200.00'});
    assert.equal(M.saldoInicialDeLaApertura(sustituida), '5200.00');
    const frase = M.fraseDeLaApertura(sustituida, F);
    assert.equal(frase.codigo, 'en_saldo_anterior');
    assert.match(frase.texto, /5\.200,00 deudor \(incluido en el saldo anterior\)/);
    assert.doesNotMatch(frase.texto, /10\.200/);
});

test('la frase de la apertura según dónde cae el corte, y ninguna con tercero', () => {
    assert.equal(M.fraseDeLaApertura(mayorDe(), F).codigo, 'en_saldo_anterior');
    assert.equal(M.fraseDeLaApertura(mayorDe({desde: '2025-12-01', apertura: {debe: '5000.00', haber: '0.00', en_rango: true}}), F).codigo,
        'en_rango');
    assert.equal(M.fraseDeLaApertura(mayorDe({desde: '2025-11-01', hasta: '2025-11-30'}), F), null);   // corte posterior
    assert.equal(M.fraseDeLaApertura(mayorDe({fecha_corte: null}), F), null);                            // sin inicio contable
    assert.equal(M.fraseDeLaApertura(mayorDe({apertura: {debe: '0.00', haber: '0.00', en_rango: false}}), F).codigo, 'sin_saldo');
    const conTercero = mayorDe({tercero: {tipo: 'cliente', id: null, identificacion: '0900000001'},
        apertura: {debe: '0.00', haber: '0.00', en_rango: false},
        avisos: [{codigo: 'tercero_sin_apertura', texto: 'El asiento de apertura no lleva tercero: este mayor no incluye el saldo inicial de cada cliente o proveedor, que está en la cartera inicial.'}]});
    assert.equal(M.fraseDeLaApertura(conTercero, F), null);
    assert.deepEqual(M.avisos(conTercero).map(a => a.codigo), ['tercero_sin_apertura']);
    assert.equal(M.textoDelTercero(conTercero.tercero), 'Cliente 0900000001');
});

test('la consulta sale de la URL sin la empresa y vuelve a la URL sin el tamaño de página', () => {
    assert.deepEqual(M.consultaDesde('?cuenta=3&desde=2026-01-01&hasta=2026-01-31&empresa=9&otro=1&pagina=', M.FILTROS_MAYOR),
        {cuenta: '3', desde: '2026-01-01', hasta: '2026-01-31'});
    assert.doesNotThrow(() => M.consultaDesde('?cuenta=%&desde=2026-01-01', M.FILTROS_MAYOR));
    const consulta = M.consultaDelMayor({cuenta: '3', desde: '2026-01-01', hasta: '', tercero_tipo: '', tercero_identificacion: ' '},
        {tercero_id: '5'}, 2);
    assert.deepEqual(consulta, {cuenta: '3', desde: '2026-01-01', pagina: '2', por_pagina: '100'});
    assert.equal(M.busquedaDe(consulta, M.FILTROS_MAYOR), '?cuenta=3&desde=2026-01-01&pagina=2');
    assert.deepEqual(M.consultaDelBalance({desde: '2026-01-01', hasta: '2026-01-31', nivel: '1', solo_con_saldo: true}),
        {desde: '2026-01-01', hasta: '2026-01-31', nivel: '1', solo_con_saldo: '1'});
    assert.deepEqual(M.consultaDelBalance({solo_con_saldo: false}), {});
});

test('la página siguiente del mayor empieza con el saldo de la anterior', () => {
    const segunda = mayorDe({paginacion: {pagina: 2, por_pagina: 1, total: 2, paginas: 2}, movimientos: [mayorDe().movimientos[1]]});
    assert.equal(M.saldoDeEntrada(segunda), '5500.00');
    assert.equal(M.saldoDeEntrada(mayorDe()), '5000.00');
    assert.equal(M.saldoDeEntrada(mayorDe({paginacion: {pagina: 3, por_pagina: 1, total: 2, paginas: 2}, movimientos: []})), null);
});

test('el cuadre dice qué parte no cuadra y las columnas de la apertura solo con importe', () => {
    assert.equal(M.cuadre(balanceDe(), F).cuadra, true);
    const roto = balanceDe({cuadra: false, totales: {...balanceDe().totales, haber: '90.00', saldo_acreedor: '5090.00'}});
    const c = M.cuadre(roto, F);
    assert.deepEqual(c.partes.map(p => p.ok), [false, true, false]);
    assert.match(c.texto, /no cuadra: revisa el debe y el haber del rango, los saldos finales/);
    assert.equal(M.conApertura(balanceDe()), false);
    assert.equal(M.conApertura(balanceDe({totales: {...balanceDe().totales, apertura_debe: '10.00'}})), true);
    assert.deepEqual(M.niveles({niveles: 3}), [1, 2, 3]);
    const banco = M.filaDelBalance(balanceDe().filas[1], balanceDe());
    assert.deepEqual(banco.mayor, {cuenta: '3', desde: '2026-01-01', hasta: '2026-01-31'});
    assert.equal(M.filaDelBalance(balanceDe().filas[0], balanceDe()).mayor, null);
});

// ---------------------------------------------------------------- las pantallas

function servidor(respuestas) {
    return pedido => {
        if (pedido.ruta === 'cuentas/') return {estado: 200, datos: {cuentas: CUENTAS}};
        const r = respuestas[pedido.ruta];
        return typeof r === 'function' ? r(pedido) : r;
    };
}

test('el mayor sin cuenta no pide el mayor: dice qué falta junto al selector', async () => {
    const p = pantalla('mayor', 'fpMayor', ['mayor_comun.js'], {busqueda: '?desde=2025-12-31&hasta=2025-12-31',
        responder: servidor({})});
    await sinPendientes();
    assert.deepEqual(p.pedidos.map(x => x.ruta), ['cuentas/']);
    const filtros = p.$('[data-fp-filtros]');
    assert.equal(filtros.desde.value, '2025-12-31');
    // Las cuentas de movimiento (también la desactivada), no las de grupo.
    assert.deepEqual(filtros.cuenta.options.map(o => o.value), ['', '3', '4', '9']);
    assert.match(filtros.cuenta.options[3].textContent, /desactivada/);
    filtros.despachar('submit');
    await sinPendientes();
    assert.deepEqual(p.pedidos.map(x => x.ruta), ['cuentas/']);
    assert.equal(filtros.cuenta.getAttribute('aria-invalid'), 'true');
    assert.match(filtros.querySelector('.invalid-feedback').textContent, /Elige la cuenta del mayor/);
    assert.equal(p.$('[data-fp-elegir]').hidden, false);
});

test('el mayor lee cuenta, desde y hasta de la URL y pinta saldo anterior, movimientos, saldo final y la apertura', async () => {
    const p = pantalla('mayor', 'fpMayor', ['mayor_comun.js'], {busqueda: '?cuenta=3&desde=2026-01-01&hasta=2026-01-31&empresa=99',
        responder: servidor({'mayor/': {estado: 200, datos: mayorDe()}})});
    await sinPendientes();
    const pedido = p.pedidos.find(x => x.ruta === 'mayor/');
    assert.deepEqual(pedido.consulta, {cuenta: '3', desde: '2026-01-01', hasta: '2026-01-31', por_pagina: '100', empresa: '7'});
    assert.equal(p.$('[data-fp-titulo]').textContent, 'Mayor de 1.1.02 · Bancos');
    const filas = p.$$('[data-fp-movimientos] tr');
    assert.deepEqual(filas.map(f => f.getAttribute('data-fila') || f.getAttribute('data-asiento')), ['anterior', '2', '3', 'final']);
    assert.match(filas[0].textContent, /Saldo anterior al 01\/01\/2026.*5\.000,00/);
    assert.match(filas[3].textContent, /Saldo final al 31\/01\/2026.*5\.600,00/);
    assert.equal(filas[2].querySelector('[data-marca]').textContent, 'Reversado');   // el reversado lleva su marca
    assert.equal(filas[1].querySelector('a').getAttribute('href'), '/contabilidad/diario/2/');
    const apertura = p.$('[data-fp-apertura]');
    assert.equal(apertura.hidden, false);
    assert.equal(apertura.getAttribute('data-codigo'), 'en_saldo_anterior');
    assert.match(apertura.textContent, /5\.000,00 deudor \(incluido en el saldo anterior\)/);
    assert.match(p.$('[data-fp-provisional]').textContent, /Provisional\..*todavía no se contabilizan/);
    assert.equal(p.$('[data-total="saldo_final"]').textContent, '5.600,00 deudor');
    assert.equal(p.ventana.url, '/mayor/?cuenta=3&desde=2026-01-01&hasta=2026-01-31');
});

test('el mayor con tercero muestra el aviso de la cartera en lugar de la frase de la apertura', async () => {
    const datos = mayorDe({tercero: {tipo: 'cliente', id: null, identificacion: '0900000001'}, apertura: {debe: '0.00', haber: '0.00', en_rango: false},
        avisos: [{codigo: 'tercero_sin_apertura', texto: 'El asiento de apertura no lleva tercero: este mayor no incluye el saldo inicial de cada cliente o proveedor, que está en la cartera inicial.'}]});
    const p = pantalla('mayor', 'fpMayor', ['mayor_comun.js'], {busqueda: '?cuenta=4&tercero_tipo=cliente&tercero_identificacion=0900000001',
        responder: servidor({'mayor/': {estado: 200, datos}})});
    await sinPendientes();
    assert.equal(p.pedidos.find(x => x.ruta === 'mayor/').consulta.tercero_identificacion, '0900000001');
    assert.equal(p.$('[data-fp-apertura]').hidden, true);
    const avisos = p.$('[data-fp-avisos]');
    assert.equal(avisos.hidden, false);
    assert.equal(avisos.querySelector('[data-aviso]').getAttribute('data-aviso'), 'tercero_sin_apertura');
    assert.match(avisos.textContent, /no incluye el saldo inicial.*Ver la cartera inicial/);
});

test('un 400 del mayor va a sus campos y lo escrito se conserva; un 409 de empresa trae su botón', async () => {
    let respuesta = {estado: 400, datos: {error: 'Revisa los datos marcados.', codigo: 'validacion',
        errores: {cuenta: ['Es una cuenta de grupo: elige una cuenta de movimiento.'], desde: ['Escribe la fecha como AAAA-MM-DD.']}}};
    const p = pantalla('mayor', 'fpMayor', ['mayor_comun.js'], {busqueda: '?cuenta=1&desde=x',
        responder: servidor({'mayor/': () => respuesta})});
    await sinPendientes();
    const filtros = p.$('[data-fp-filtros]');
    assert.equal(filtros.cuenta.getAttribute('aria-invalid'), 'true');
    assert.equal(filtros.desde.getAttribute('aria-invalid'), 'true');
    assert.equal(filtros.desde.value, 'x');
    respuesta = {estado: 409, datos: {error: 'La empresa activa cambió en otra pestaña.', codigo: 'empresa_cambiada'}};
    escribir(filtros.desde, '2026-01-01');
    filtros.despachar('submit');
    await sinPendientes();
    assert.match(p.mensaje.textContent, /La empresa activa cambió.*Recargar la empresa activa/);
});

test('el balance: provisional con sus causas y su enlace, cuadre a la vista y sin columnas de apertura si no hay', async () => {
    const p = pantalla('balance', 'fpBalance', ['mayor_comun.js'], {busqueda: '?desde=2026-01-01&hasta=2026-01-31',
        responder: servidor({'balance/': {estado: 200, datos: balanceDe()}})});
    await sinPendientes();
    assert.deepEqual(p.pedidos[0].consulta, {desde: '2026-01-01', hasta: '2026-01-31', empresa: '7'});
    const provisional = p.$('[data-fp-provisional]');
    assert.equal(provisional.hidden, false);
    const causa = provisional.querySelector('[data-causa="pendientes_de_confirmar"]');
    assert.match(causa.textContent, /borrador sin confirmar.*\(1\).*Ver los borradores/);
    assert.equal(causa.querySelector('a').getAttribute('href'), '/contabilidad/asientos/');
    const cuadre = p.$('[data-fp-cuadre]');
    assert.equal(cuadre.getAttribute('data-cuadra'), 'true');
    assert.match(cuadre.textContent, /^Cuadra\./);
    assert.ok(p.$$('th[data-columna="apertura"]').every(c => c.hidden));
    const filas = p.$$('[data-fp-filas] tr');
    assert.equal(filas.length, 3);
    assert.equal(filas[0].querySelector('a'), null);   // un grupo no enlaza
    assert.equal(filas[1].querySelector('a').getAttribute('href'), '/contabilidad/mayor/?cuenta=3&desde=2026-01-01&hasta=2026-01-31');
    assert.equal(filas[1].querySelector('[data-sangria]').getAttribute('data-sangria'), '1');
    assert.match(filas[2].textContent, /5\.000,00 acreedor/);
    assert.deepEqual(p.$('[data-fp-filtros]').nivel.options.map(o => o.value), ['', '1', '2']);
    assert.equal(p.$('[data-total="saldo_deudor"]').textContent, '5.100,00');
});

test('el balance con el corte en el rango muestra las columnas de la apertura', async () => {
    const datos = balanceDe({desde: '2025-12-01', filas: [fila(3, '1.1.02', 'Bancos', 'movimiento', 1, {apertura_debe: '5000.00', saldo_deudor: '5000.00'})],
        totales: {...balanceDe().totales, apertura_debe: '5000.00', apertura_haber: '5000.00'}, provisional: false, causas_detalle: []});
    const p = pantalla('balance', 'fpBalance', ['mayor_comun.js'], {busqueda: '?desde=2025-12-01&hasta=2026-01-31&solo_con_saldo=1',
        responder: servidor({'balance/': {estado: 200, datos}})});
    await sinPendientes();
    assert.equal(p.pedidos[0].consulta.solo_con_saldo, '1');
    assert.ok(p.$$('th[data-columna="apertura"]').every(c => !c.hidden));
    assert.equal(p.$$('[data-fp-filas] td[data-columna="apertura"]').length, 2);
    assert.equal(p.$('[data-fp-provisional]').hidden, true);
});
