/* Asientos manuales (paquete U5): la lógica sin DOM (static/contabilidad/js/asientos_comun.js) y las pantallas (la bandeja,
   asientos.js, y el asiento nuevo o su borrador, asiento_nuevo.js) cargadas sobre su plantilla de verdad con un `fetch` de
   mentira (tests/frontend/pantallas_u5.cjs). `node --test tests/frontend/`. Las respuestas son las de la API de P6
   (interfaz-pendiente/P6.md), recortadas, con datos ficticios. */
const {test} = require('node:test');
const assert = require('node:assert/strict');
const A = require('../../static/contabilidad/js/asientos_comun.js');
const {pantalla, sinPendientes, escribir, C} = require('./pantallas_u5.cjs');
const F = C.formato;

const CUENTAS = [
    {id: 1, codigo: '1', nombre: 'ACTIVO', tipo: 'grupo', activa: true, auxiliar: ''},
    {id: 2, codigo: '1.1.01', nombre: 'Caja', tipo: 'movimiento', activa: true, auxiliar: ''},
    {id: 3, codigo: '1.1.02', nombre: 'Bancos', tipo: 'movimiento', activa: true, auxiliar: 'banco'},
    {id: 8, codigo: '1.1.08', nombre: 'Caja chica cerrada', tipo: 'movimiento', activa: false, auxiliar: ''},
    {id: 11, codigo: '3.1.01', nombre: 'Capital social', tipo: 'movimiento', activa: true, auxiliar: ''}];
const AVISO_BANCOS = 'La cuenta 1.1.02 Bancos lleva detalle (Bancos): este asiento cambia su saldo en el libro, pero no el de su detalle.';

function funciones({registrar = true, confirmar = true, reversar = true, estado = 'disponible'} = {}) {
    return {asientos_manuales: {estado, texto: 'Disponible.', acciones: {ver: true, registrar, confirmar, reversar}, faltan: [], avisos: []},
        diario_mayor: {estado: 'disponible', acciones: {ver: true}}};
}

function expediente(extra = {}) {
    return {id: 7, version: 1, fecha: '2026-01-15', origen: 'manual', evento: 'manual', concepto: 'Aporte de capital',
        motivo: 'Aporte del socio (ficticio)', referencia: 'Acta 01/2026', sin_respaldo: false, documento: null, tercero: '',
        importe: '100.00', estado: 'borrador',
        lineas: [{linea: 1, cuenta: {id: 3, codigo: '1.1.02', nombre: 'Bancos'}, concepto: '', debe: '100.00', haber: '0.00', tercero: null,
            selector: '', dimension: '', clave: '', concepto_tributario: ''},
        {linea: 2, cuenta: {id: 11, codigo: '3.1.01', nombre: 'Capital social'}, concepto: '', debe: '0.00', haber: '100.00',
            tercero: {tipo: 'otro', id: null, identificacion: '0912345678', nombre: 'SOCIO FICTICIO'}, selector: '', dimension: '',
            clave: '', concepto_tributario: 'iva_ventas'}],
        totales: {debe: '100.00', haber: '100.00', cuadra: true}, excepciones: [], regla: null, asiento: null, reverso: null,
        divergente: false, anulacion_pendiente: false,
        capacidades: {resolver: false, confirmar: true, reprocesar: false, sin_efecto: false, editar_lineas: true, recontabilizar: false,
            descartar: true, reversar: false},
        avisos: [{codigo: 'cuenta_con_detalle', cuenta_id: 3, texto: AVISO_BANCOS}],
        creado_por: 'contador.demo', creado_en: '2026-11-18T08:56:21.304700+00:00', confirmado_por: null, confirmado_en: null,
        descarte: null, ...extra};
}

const CONFIRMADO = expediente({version: 2, estado: 'confirmado', asiento: {id: 21, numero: '2026-000003', fecha: '2026-01-15'},
    capacidades: {resolver: false, confirmar: false, reprocesar: false, sin_efecto: false, editar_lineas: false, recontabilizar: false,
        descartar: false, reversar: true}, confirmado_por: 'contador.demo', confirmado_en: '2026-11-18T09:00:00+00:00'});
const DESCARTADO = expediente({id: 8, version: 2, estado: 'descartado', referencia: '', sin_respaldo: true,
    capacidades: {...CONFIRMADO.capacidades, reversar: false}, descarte: {motivo: 'Duplicado', por: 'contador.demo', en: '2026-11-18T09:00:00+00:00'}});
const DE_CARTERA = expediente({id: 9, origen: 'aplicacion_auxiliar', evento: 'registro', concepto: '', motivo: '', referencia: null,
    sin_respaldo: null, estado: 'pendiente', tercero: 'CLIENTE FICTICIO 1', lineas: [], avisos: [],
    documento: {tipo: 'aplicacion_auxiliar', id: 1, numero: '001-001-000000001', url: null,
        recurso: {tipo: 'auxiliar_apertura', id: 1, api: '/contabilidad/api/apertura/cartera/1/'}},
    capacidades: {...CONFIRMADO.capacidades, reversar: false}});

// ---------------------------------------------------------------- lógica sin DOM

test('las rutas son las de P6 y la del plan de cuentas; los id de asientos/ son de expediente', () => {
    assert.equal(A.ruta('asientos'), 'asientos/');
    assert.equal(A.ruta('expediente', 7), 'asientos/7/');
    assert.equal(A.ruta('manuales'), 'asientos/manuales/');
    assert.equal(A.ruta('manual', 7), 'asientos/manuales/7/');
    assert.equal(A.ruta('descartar', 7), 'asientos/manuales/7/descartar/');
    assert.equal(A.ruta('confirmar', 7), 'asientos/7/confirmar/');
    assert.equal(A.ruta('reversar', 21), 'diario/21/reversar/');
    assert.throws(() => A.ruta('manual'), /necesita un id/);
});

test('«Sin respaldo» solo con sin_respaldo === true y nunca en un descartado ni en un cobro de la cartera', () => {
    assert.equal(A.sinRespaldo(expediente({sin_respaldo: true})), true);
    assert.equal(A.sinRespaldo(expediente()), false);
    assert.equal(A.sinRespaldo(DESCARTADO), false);
    assert.equal(A.sinRespaldo(DE_CARTERA), false);
    assert.equal(A.sinRespaldo(expediente({sin_respaldo: true, estado: 'anulado'})), true);
});

test('la consulta de la bandeja: todos los meses es mes=todos; la URL sin la empresa', () => {
    assert.deepEqual(A.consultaDeLaBandeja({todos: true, mes: '2026-01', estado: 'borrador', sin_respaldo: '1'}, {codigo: 'asiento_descuadrado'}, 2),
        {mes: 'todos', estado: 'borrador', sin_respaldo: '1', codigo: 'asiento_descuadrado', pagina: '2', por_pagina: '50'});
    assert.deepEqual(A.consultaDeLaBandeja({mes: '2026-01'}, {}, 1), {mes: '2026-01', por_pagina: '50'});
    assert.deepEqual(A.consultaDesde('?mes=todos&empresa=9&otro=1&estado='), {mes: 'todos'});
    assert.equal(A.busquedaDe({mes: 'todos', por_pagina: '50', estado: 'borrador'}), '?mes=todos&estado=borrador');
});

test('los borradores de otros meses, sin el que se está mirando', () => {
    const resumen = {pendientes: [{mes: '2026-01', cantidad: 2}, {mes: '2026-02', cantidad: 1}]};
    assert.deepEqual(A.pendientesDeOtrosMeses(resumen, '2026-01'), [{mes: '2026-02', cantidad: 1, texto: '1 borrador en febrero de 2026'}]);
    assert.equal(A.pendientesDeOtrosMeses(resumen, 'todos').length, 2);
    assert.equal(A.pendientesDeOtrosMeses(resumen, 'todos')[0].texto, '2 borradores en enero de 2026');
});

test('quién puede qué: modo y botones con cada rol y cada expediente', () => {
    assert.equal(A.modo(funciones(), null), 'nuevo');
    assert.equal(A.modo(funciones({registrar: false}), null), 'sin_permiso');
    assert.equal(A.modo(funciones({estado: 'datos_por_completar'}), null), 'sin_permiso');
    assert.equal(A.modo(funciones(), expediente()), 'editar');
    assert.equal(A.modo(funciones({registrar: false}), expediente({capacidades: {...expediente().capacidades, editar_lineas: false}})), 'ver');
    assert.equal(A.modo(funciones(), CONFIRMADO), 'ver');
    assert.equal(A.modo(funciones(), DE_CARTERA), 'ver');
    assert.deepEqual(A.botones(funciones(), null), {guardar: true, confirmar: true, descartar: false, reversar: false});
    assert.deepEqual(A.botones(funciones({confirmar: false}), expediente()), {guardar: true, confirmar: false, descartar: true, reversar: false});
    assert.deepEqual(A.botones(funciones(), CONFIRMADO), {guardar: false, confirmar: false, descartar: false, reversar: true});
    assert.deepEqual(A.botones(funciones(), DESCARTADO), {guardar: false, confirmar: false, descartar: false, reversar: false});
    assert.deepEqual(A.enlaceDe(DE_CARTERA), {codigo: 'cartera', parametros: null, consulta: {}, texto: 'Ver en la cartera inicial'});
    assert.equal(A.enlaceDe(expediente()).texto, 'Abrir el borrador');
    assert.equal(A.enlaceDe(CONFIRMADO).texto, 'Ver el asiento');
});

test('las líneas que se envían: importes por importeEscrito, cuentas por su etiqueta o su código, tercero sin id', () => {
    const indice = A.indiceDeCuentas(CUENTAS);
    assert.deepEqual(indice.opciones.map(o => o.valor), ['1.1.01 · Caja', '1.1.02 · Bancos', '3.1.01 · Capital social']);
    assert.equal(A.cuentaDe(' 1.1.02  ·  BANCOS ', indice).id, 3);
    assert.equal(A.cuentaDe('3.1.01', indice).id, 11);
    assert.equal(A.cuentaDe('1.1.08', indice).id, 8);   // desactivada: se envía y el servidor dice por qué no vale
    assert.equal(A.cuentaDe('Bancos', indice), null);
    const r = A.lineasDelEnvio([{cuenta: '1.1.02 · Bancos', debe: '1234,5'}, {cuenta: '3.1.01', haber: '1234.50',
        tercero_tipo: 'otro', tercero_identificacion: ' 0912345678 ', tercero_nombre: 'SOCIO', concepto_tributario: 'iva_ventas'}], indice, F);
    assert.deepEqual(r.errores, {});
    assert.deepEqual(r.lineas, [
        {cuenta_id: 3, debe: '1234.50', haber: null, concepto: '', tercero: null, concepto_tributario: ''},
        {cuenta_id: 11, debe: null, haber: '1234.50', concepto: '', tercero: {tipo: 'otro', identificacion: '0912345678', nombre: 'SOCIO'},
            concepto_tributario: 'iva_ventas'}]);
    const malas = A.lineasDelEnvio([{cuenta: '1.1.02', debe: '1.234,50'}, {}, {cuenta: 'nada', haber: '1'}, {debe: '1'},
        {cuenta: '1.1.01', tercero_nombre: 'X'}], indice, F);
    assert.deepEqual(Object.keys(malas.errores), ['lineas.0.debe', 'lineas.1.cuenta_id', 'lineas.2.cuenta_id', 'lineas.3.cuenta_id',
        'lineas.4.tercero']);
});

test('los totales de lo escrito, en centavos; el cuadre que vale es el del servidor', () => {
    assert.deepEqual(A.totalesEscritos([{debe: '0,10'}, {debe: '0,20'}, {haber: '0.30'}], F),
        {debe: '0.30', haber: '0.30', diferencia: '0.00', cuadra: true, completos: true});
    assert.deepEqual(A.totalesEscritos([{debe: '100'}, {haber: '90'}, {haber: '1.000'}], F),
        {debe: '100.00', haber: '90.00', diferencia: '10.00', cuadra: false, completos: false});
});

test('lo guardado vuelve al formulario igual y «sin cambios» se reconoce', () => {
    const valores = A.valoresDe(expediente());
    assert.deepEqual(valores.lineas[1], {cuenta: '3.1.01 · Capital social', debe: '', haber: '100.00', concepto: '', tercero_tipo: 'otro',
        tercero_identificacion: '0912345678', tercero_nombre: 'SOCIO FICTICIO', concepto_tributario: 'iva_ventas'});
    const indice = A.indiceDeCuentas(CUENTAS);
    const cabecera = {tipo: 'manual', fecha: '2026-01-15', concepto: 'Aporte de capital', motivo: 'Aporte del socio (ficticio)', referencia: 'Acta 01/2026'};
    assert.equal(A.mismoContenido(cabecera, valores.lineas, expediente(), indice, F), true);
    assert.equal(A.mismoContenido({...cabecera, concepto: 'Aporte de capital '}, valores.lineas, expediente(), indice, F), true);
    assert.equal(A.mismoContenido(cabecera, [valores.lineas[0], {...valores.lineas[1], haber: '100,01'}], expediente(), indice, F), false);
    assert.equal(A.mismoContenido(cabecera, valores.lineas, null, indice, F), false);
});

test('qué hacer con cada respuesta que no fue un éxito', () => {
    const r = (estado, datos) => C.clasificar({estado, datos});
    assert.deepEqual(A.queHacerCon(r(409, {error: 'Este formulario ya se guardó como borrador: ábrelo para revisarlo o corregirlo.',
        codigo: 'clave_usada', asiento: expediente()})), {accion: 'abrir', expediente: expediente()});
    assert.equal(A.queHacerCon(r(409, {error: 'x', codigo: 'clave_usada'})).accion, 'aviso');
    assert.equal(A.queHacerCon(r(409, {error: 'x', codigo: 'version', asiento: expediente({version: 3})})).expediente.version, 3);
    assert.equal(A.queHacerCon(r(409, {error: 'x', codigo: 'estado', estado: 'descartado', permitidos: ['borrador'], asiento: DESCARTADO})).accion, 'releer');
    assert.equal(A.queHacerCon(r(409, {error: 'x', codigo: 'ya_confirmado', asiento: CONFIRMADO})).accion, 'releer');
    assert.equal(A.queHacerCon(r(409, {error: 'x', codigo: 'no_es_manual', recurso: DE_CARTERA.documento.recurso})).accion, 'cartera');
    assert.deepEqual(A.queHacerCon(r(409, {error: 'x', codigo: 'con_excepciones', excepciones: [{codigo: 'asiento_descuadrado', texto: 't'}]})).excepciones,
        [{codigo: 'asiento_descuadrado', texto: 't'}]);
    assert.deepEqual(A.queHacerCon(r(400, {error: 'x', codigo: 'cuenta_inactiva', errores: {'lineas.0.cuenta_id': ['La cuenta está desactivada.']}})),
        {accion: 'errores', errores: {'lineas.0.cuenta_id': ['La cuenta está desactivada.']}});
    assert.deepEqual(A.queHacerCon(r(409, {error: 'El período 2026-01 está cerrado.', codigo: 'periodo_cerrado'})),
        {accion: 'errores', errores: {fecha: ['El período 2026-01 está cerrado.']}});
    for (const otra of [r(409, {error: 'x', codigo: 'empresa_cambiada'}), r(413, null), r(403, {error: 'x', codigo: 'sin_permiso'}),
        r(403, {error: 'x', codigo: 'plan', plan: 'requerido', causa: 'licencia'}), r(200, null)]) {
        assert.equal(A.queHacerCon(otra).accion, 'aviso', otra.tipo);
    }
    assert.deepEqual(A.avisosPorCuenta(expediente()), {3: [AVISO_BANCOS]});
    assert.equal(A.hoy(Date.UTC(2026, 0, 1, 3, 0)), '2025-12-31');   // las 22:00 del 31 en Ecuador
});

// ---------------------------------------------------------------- la bandeja

function bandeja(extra = {}) {
    return {mes: '2026-01', asientos: [expediente({sin_respaldo: true}), {...CONFIRMADO, id: 10}, DESCARTADO, DE_CARTERA],
        resumen: {por_estado: {pendiente: 1, borrador: 1, con_excepcion: 0, confirmado: 1, anulado: 0, sin_efecto: 0, descartado: 1},
            por_excepcion: [], sin_respaldo: 1, pendientes: [{mes: '2026-01', cantidad: 1}, {mes: '2026-02', cantidad: 2}],
            sin_expediente: null, sin_procesar: null, no_contabilizables: {pruebas_o_sin_autorizar: null, calculado_en: null}},
        motor: null, capacidades: {registrar: true, confirmar: true, reversar: true, procesar: false},
        paginacion: {pagina: 1, por_pagina: 50, total: 4, paginas: 1}, ...extra};
}

test('la bandeja: «Sin respaldo» en el borrador sin referencia y no en el descartado; los borradores de otros meses', async () => {
    const p = pantalla('asientos', 'fpAsientos', ['asientos_comun.js'], {busqueda: '?mes=2026-01', pagina: {funciones: funciones()},
        responder: () => ({estado: 200, datos: bandeja()})});
    await sinPendientes();
    assert.deepEqual(p.pedidos[0].consulta, {mes: '2026-01', por_pagina: '50', empresa: '7'});
    const filas = p.$$('[data-fp-filas] tr');
    const marcas = Object.fromEntries(filas.map(f => [f.getAttribute('data-expediente'), !!f.querySelector('[data-fp-sin-respaldo]')]));
    assert.deepEqual(marcas, {7: true, 10: false, 8: false, 9: false});
    assert.equal(filas.find(f => f.getAttribute('data-estado') === 'descartado').querySelector('[data-fp-sin-respaldo]'), null);
    assert.equal(filas.find(f => f.getAttribute('data-estado') === 'confirmado').querySelector('[data-fp-sin-respaldo]'), null);
    const pendientes = p.$('[data-fp-pendientes]');
    assert.equal(pendientes.hidden, false);
    assert.deepEqual(pendientes.querySelectorAll('li').map(l => l.getAttribute('data-mes')), ['2026-02']);
    assert.equal(pendientes.querySelector('a').getAttribute('href'), '/contabilidad/asientos/?mes=2026-02&estado=borrador');
    assert.equal(p.$('[data-contador="sin_respaldo"]').textContent, '1Sin respaldo (ver solo estos)');
    assert.equal(filas.find(f => f.getAttribute('data-origen') === 'aplicacion_auxiliar').querySelector('[data-fp-abrir]').getAttribute('href'),
        '/contabilidad/apertura/cartera/');
    assert.equal(filas[0].querySelector('[data-fp-abrir]').getAttribute('href'), '/contabilidad/asientos/nuevo/?expediente=7');
    assert.equal(p.$('[data-fp-nuevo] a').getAttribute('href'), '/contabilidad/asientos/nuevo/');
    // «Sin respaldo» del resumen filtra la bandeja.
    p.$('[data-contador="sin_respaldo"]').click();
    await sinPendientes();
    assert.equal(p.pedidos.at(-1).consulta.sin_respaldo, '1');
});

test('la bandeja con mes=todos marca «Todos los meses» y Consulta no ve el botón de registrar', async () => {
    const p = pantalla('asientos', 'fpAsientos', ['asientos_comun.js'], {busqueda: '?mes=todos', pagina: {funciones: funciones({registrar: false})},
        responder: () => ({estado: 200, datos: bandeja({mes: 'todos'})})});
    await sinPendientes();
    assert.equal(p.pedidos[0].consulta.mes, 'todos');
    assert.equal(p.$('[data-fp-filtros]').todos.checked, true);
    assert.match(p.$('[data-fp-resumen]').textContent, /^Todos los meses/);
    assert.equal(p.$('[data-fp-nuevo]').hidden, true);
    assert.equal(p.$$('[data-fp-pendientes] li').length, 2);
});

// ---------------------------------------------------------------- el asiento nuevo

const GUIONES = ['libro_comun.js', 'asientos_comun.js'];

function servidor(manejar) {
    return pedido => (pedido.ruta === 'cuentas/' ? {estado: 200, datos: {cuentas: CUENTAS}} : manejar(pedido));
}

function filas(p) {
    return p.$$('[data-lista="lineas"] tr[data-fila]');
}

function escribirFila(tr, valores) {
    Object.entries(valores).forEach(([nombre, valor]) => escribir(tr.querySelector(`[name="${nombre}"]`), valor));
}

function llenarCabecera(p, valores) {
    Object.entries(valores).forEach(([nombre, valor]) => escribir(p.$('[data-fp-borrador]')[nombre], valor));
}

const CABECERA = {fecha: '2026-01-15', concepto: 'Aporte de capital', motivo: 'Aporte del socio (ficticio)', referencia: 'Acta 01/2026'};

test('alta: lo escrito viaja con su clave, el borrador se abre en la URL y el siguiente «Guardar» lo edita', async () => {
    const p = pantalla('asiento_nuevo', 'fpAsientoNuevo', GUIONES, {pagina: {funciones: funciones(), acceso: funciones().asientos_manuales},
        responder: servidor(pedido => (pedido.metodo === 'POST' ? {estado: 201, datos: {asiento: expediente(), repetido: false}}
            : {estado: 200, datos: {asiento: expediente({version: 2, concepto: 'Aporte del socio'})}}))});
    await sinPendientes();
    assert.equal(p.$('[data-fp-borrador]').hidden, false);
    assert.equal(filas(p).length, 2);
    assert.deepEqual(filas(p).map(f => f.getAttribute('data-fila')), ['0', '1']);
    assert.match(p.$('[data-fp-borrador]').fecha.value, /^\d{4}-\d{2}-\d{2}$/);   // propone hoy
    llenarCabecera(p, CABECERA);
    escribirFila(filas(p)[0], {cuenta: '1.1.02 · Bancos', debe: '100,00'});
    escribirFila(filas(p)[1], {cuenta: '3.1.01', haber: '100'});
    assert.equal(p.$('[data-total="diferencia"]').textContent, 'Cuadra');
    p.$('[data-fp-guardar]').click();
    await sinPendientes();
    const alta = p.pedidos.find(x => x.metodo === 'POST');
    assert.equal(alta.ruta, 'asientos/manuales/');
    assert.deepEqual(alta.cuerpo, {tipo: 'manual', ...CABECERA, empresa: 7, clave: 'clave-sugerida-0001',
        lineas: [{cuenta_id: 3, debe: '100.00', haber: null, concepto: '', tercero: null, concepto_tributario: ''},
            {cuenta_id: 11, debe: null, haber: '100.00', concepto: '', tercero: null, concepto_tributario: ''}]});
    assert.equal(p.ventana.url, '/asiento_nuevo/?expediente=7');
    assert.match(p.mensaje.textContent, /Se guardó el borrador \(expediente N\.º 7\)/);
    assert.match(p.$('[data-fp-titulo]').textContent, /Borrador · expediente N\.º 7/);
    // El aviso de la cuenta con detalle, junto a su línea y con el texto del servidor tal cual.
    const aviso = filas(p)[0].querySelector('[data-fp-aviso-linea]');
    assert.equal(aviso.hidden, false);
    assert.equal(aviso.textContent, AVISO_BANCOS);
    assert.equal(filas(p)[1].querySelector('[data-fp-aviso-linea]').hidden, true);
    assert.equal(p.$('[data-fp-abrir-descarte]').hidden, false);
    escribir(p.$('[data-fp-borrador]').concepto, 'Aporte del socio');
    p.$('[data-fp-guardar]').click();
    await sinPendientes();
    const edicion = p.pedidos.find(x => x.metodo === 'PATCH');
    assert.equal(edicion.ruta, 'asientos/manuales/7/');
    assert.equal(edicion.cuerpo.version, 1);
    assert.equal(edicion.cuerpo.concepto, 'Aporte del socio');
    assert.equal(edicion.cuerpo.clave, undefined);
    assert.match(p.mensaje.textContent, /Se guardaron los cambios/);
});

test('el doble clic en «Guardar» manda un solo envío', async () => {
    let soltar;
    const p = pantalla('asiento_nuevo', 'fpAsientoNuevo', GUIONES, {pagina: {funciones: funciones(), acceso: funciones().asientos_manuales},
        responder: servidor(() => new Promise(listo => { soltar = () => listo({estado: 201, datos: {asiento: expediente(), repetido: false}}); }))});
    await sinPendientes();
    llenarCabecera(p, CABECERA);
    escribirFila(filas(p)[0], {cuenta: '1.1.02', debe: '100'});
    escribirFila(filas(p)[1], {cuenta: '3.1.01', haber: '100'});
    p.$('[data-fp-guardar]').click();
    p.$('[data-fp-guardar]').click();
    await sinPendientes();
    soltar();
    await sinPendientes();
    assert.equal(p.pedidos.filter(x => x.metodo === 'POST').length, 1);
});

test('un 409 clave_usada con asiento abre ese borrador sin perder lo escrito: el siguiente «Guardar» es su PATCH', async () => {
    const guardado = expediente({id: 12, concepto: 'Lo que llegó a guardarse'});
    const p = pantalla('asiento_nuevo', 'fpAsientoNuevo', GUIONES, {pagina: {funciones: funciones(), acceso: funciones().asientos_manuales},
        responder: servidor(pedido => (pedido.metodo === 'POST'
            ? {estado: 409, datos: {error: 'Este formulario ya se guardó como borrador: ábrelo para revisarlo o corregirlo.',
                codigo: 'clave_usada', asiento: guardado}}
            : {estado: 200, datos: {asiento: expediente({id: 12, version: 2, concepto: 'Lo corregido'})}}))});
    await sinPendientes();
    llenarCabecera(p, {...CABECERA, concepto: 'Lo corregido'});
    escribirFila(filas(p)[0], {cuenta: '1.1.02', debe: '100'});
    escribirFila(filas(p)[1], {cuenta: '3.1.01', haber: '100'});
    p.$('[data-fp-guardar]').click();
    await sinPendientes();
    assert.equal(p.ventana.url, '/asiento_nuevo/?expediente=12');
    assert.equal(p.recargas, 0);
    assert.match(p.mensaje.textContent, /ya se guardó como borrador.*sigue en el formulario/);
    assert.equal(p.$('[data-fp-borrador]').concepto.value, 'Lo corregido');   // lo escrito no se pierde
    p.$('[data-fp-guardar]').click();
    await sinPendientes();
    const edicion = p.pedidos.find(x => x.metodo === 'PATCH');
    assert.deepEqual([edicion.ruta, edicion.cuerpo.version, edicion.cuerpo.concepto], ['asientos/manuales/12/', 1, 'Lo corregido']);
    assert.equal(p.pedidos.filter(x => x.metodo === 'POST').length, 1);
});

test('los errores por línea van a su fila; lo que no se puede enviar se marca sin enviar', async () => {
    const p = pantalla('asiento_nuevo', 'fpAsientoNuevo', GUIONES, {pagina: {funciones: funciones(), acceso: funciones().asientos_manuales},
        responder: servidor(() => ({estado: 400, datos: {error: 'Revisa los datos marcados.', codigo: 'validacion',
            errores: {'lineas.0.cuenta_id': ['Es una cuenta de grupo: no recibe movimientos.'],
                'lineas.1.debe': ['Escribe un importe mayor que cero en el debe o en el haber, no en los dos.'],
                motivo: ['Indica el motivo (hasta 300 caracteres).']}}}))});
    await sinPendientes();
    llenarCabecera(p, {...CABECERA, motivo: ''});
    escribirFila(filas(p)[0], {cuenta: '9.9.99', debe: '1.000,00'});   // ni la cuenta ni el importe valen
    escribirFila(filas(p)[1], {cuenta: '3.1.01', debe: '10', haber: '10'});
    p.$('[data-fp-guardar]').click();
    await sinPendientes();
    assert.equal(p.pedidos.filter(x => x.metodo === 'POST').length, 0);   // no se envió nada
    assert.equal(filas(p)[0].querySelector('[name="cuenta"]').getAttribute('aria-invalid'), 'true');
    assert.equal(filas(p)[0].querySelector('[name="debe"]').getAttribute('aria-invalid'), 'true');
    assert.match(p.mensaje.textContent, /no se envió nada/);
    escribirFila(filas(p)[0], {cuenta: '1', debe: '10'});   // una cuenta de grupo: la lista la conoce y el servidor dice por qué no
    p.$('[data-fp-guardar]').click();
    await sinPendientes();
    assert.equal(p.pedidos.filter(x => x.metodo === 'POST').length, 1);
    const cuenta = filas(p)[0].querySelector('[name="cuenta"]');
    assert.equal(cuenta.getAttribute('aria-invalid'), 'true');
    assert.equal(cuenta.nextSibling.textContent, 'Es una cuenta de grupo: no recibe movimientos.');
    const debe = filas(p)[1].querySelector('[name="debe"]');
    assert.match(debe.nextSibling.textContent, /no en los dos/);
    assert.equal(p.$('[data-fp-borrador]').motivo.getAttribute('aria-invalid'), 'true');
    assert.equal(debe.value, '10');   // lo escrito se conserva
});

test('un 409 version conserva lo escrito y ofrece ver cómo quedó', async () => {
    const ahora = expediente({version: 3, concepto: 'Lo que guardó otra persona'});
    const p = pantalla('asiento_nuevo', 'fpAsientoNuevo', GUIONES, {busqueda: '?expediente=7',
        pagina: {funciones: funciones(), acceso: funciones().asientos_manuales},
        responder: servidor(pedido => (pedido.metodo === 'GET' ? {estado: 200, datos: {asiento: {...expediente(), historial: []}}}
            : {estado: 409, datos: {error: 'Otra persona cambió este asiento mientras lo editabas: revisa cómo quedó y vuelve a intentarlo.',
                codigo: 'version', asiento: ahora}}))});
    await sinPendientes();
    assert.equal(p.$('[data-fp-borrador]').getAttribute('data-modo'), 'editar');
    assert.equal(filas(p)[1].querySelector('[name="tercero_tipo"]').value, 'otro');
    assert.equal(filas(p)[1].querySelector('[name="concepto_tributario"]').value, 'iva_ventas');
    escribir(p.$('[data-fp-borrador]').concepto, 'Mi cambio');
    p.$('[data-fp-guardar]').click();
    await sinPendientes();
    assert.match(p.mensaje.textContent, /Otra persona cambió/);
    assert.equal(p.$('[data-fp-borrador]').concepto.value, 'Mi cambio');
    p.mensaje.querySelector('[data-fp-ver-guardado]').click();
    await sinPendientes();
    assert.equal(p.$('[data-fp-borrador]').concepto.value, 'Lo que guardó otra persona');
    assert.equal(p.$('[data-dato="version"]').textContent, '3');
});

test('guardar y confirmar: si lo escrito es lo guardado, confirma con su versión y su clave; luego, solo ver y reversar', async () => {
    const libro = {confirmado: false};
    const p = pantalla('asiento_nuevo', 'fpAsientoNuevo', GUIONES, {busqueda: '?expediente=7',
        pagina: {funciones: funciones(), acceso: funciones().asientos_manuales},
        responder: servidor(pedido => {
            if (pedido.ruta === 'asientos/7/confirmar/') {
                libro.confirmado = true;
                return {estado: 200, datos: {asiento: CONFIRMADO, repetido: false}};
            }
            if (pedido.metodo === 'GET') return {estado: 200, datos: {asiento: {...(libro.confirmado ? CONFIRMADO : expediente()), historial: []}}};
            return {estado: 500, datos: {error: 'no debería'}};
        })});
    await sinPendientes();
    p.$('[data-fp-confirmar]').click();
    await sinPendientes();
    const envios = p.pedidos.filter(x => x.metodo !== 'GET');
    assert.deepEqual(envios.map(x => x.ruta), ['asientos/7/confirmar/']);   // sin PATCH: nada cambió
    assert.equal(envios[0].cuerpo.version, 1);
    assert.match(envios[0].cuerpo.clave, /^[0-9a-f]{32}$/);
    assert.match(p.mensaje.textContent, /entró al libro como el asiento N\.º 2026-000003/);
    assert.equal(p.$('[data-fp-borrador]').getAttribute('data-modo'), 'ver');
    assert.equal(filas(p)[0].querySelector('[name="cuenta"]').disabled, true);
    assert.equal(p.$('[data-fp-botones]').hidden, true);
    assert.equal(p.$('[data-fp-acciones]').hidden, false);
    assert.deepEqual(p.$$('[data-fp-enlaces] [data-enlace="mayor"]').map(a => a.getAttribute('href')), [
        '/contabilidad/mayor/?cuenta=3&desde=2026-01-01&hasta=2026-01-31', '/contabilidad/mayor/?cuenta=11&desde=2026-01-01&hasta=2026-01-31']);
});

test('el descuadrado se guarda y no se confirma: no se pide la confirmación', async () => {
    const descuadrado = expediente({totales: {debe: '100.00', haber: '90.00', cuadra: false},
        capacidades: {...expediente().capacidades, confirmar: false},
        excepciones: [{codigo: 'asiento_descuadrado', texto: 'El asiento no cuadra: el debe suma 100.00 y el haber 90.00.', linea: null,
            nivel: 'bloquea', detalle: {debe: '100.00', haber: '90.00', diferencia: '10.00'}}]});
    const p = pantalla('asiento_nuevo', 'fpAsientoNuevo', GUIONES, {pagina: {funciones: funciones(), acceso: funciones().asientos_manuales},
        responder: servidor(() => ({estado: 201, datos: {asiento: descuadrado, repetido: false}}))});
    await sinPendientes();
    llenarCabecera(p, CABECERA);
    escribirFila(filas(p)[0], {cuenta: '1.1.02', debe: '100'});
    escribirFila(filas(p)[1], {cuenta: '3.1.01', haber: '90'});
    assert.equal(p.$('[data-total="diferencia"]').textContent, '10,00');
    p.$('[data-fp-confirmar]').click();
    await sinPendientes();
    assert.deepEqual(p.pedidos.filter(x => x.metodo !== 'GET').map(x => x.ruta), ['asientos/manuales/']);
    assert.match(p.mensaje.textContent, /todavía no se puede confirmar.*no cuadra/);
    assert.match(p.$('[data-fp-excepciones]').textContent, /no cuadra/);
});

test('Consulta (o el plan vencido) no ve el formulario de alta', async () => {
    const p = pantalla('asiento_nuevo', 'fpAsientoNuevo', GUIONES, {pagina: {funciones: funciones({registrar: false, confirmar: false, reversar: false}),
        acceso: funciones({registrar: false}).asientos_manuales}, responder: servidor(() => null)});
    await sinPendientes();
    assert.equal(p.$('[data-fp-borrador]').hidden, true);
    assert.equal(p.$('[data-fp-sin-permiso]').hidden, false);
    assert.match(p.$('[data-fp-sin-permiso]').textContent, /puede ver los asientos manuales, pero no registrarlos/);
    assert.equal(p.pedidos.length, 0);
});

test('el expediente descartado no lleva «Sin respaldo»; el borrador sin referencia, sí', async () => {
    for (const [datos, marca] of [[DESCARTADO, false], [expediente({referencia: '', sin_respaldo: true}), true]]) {
        const p = pantalla('asiento_nuevo', 'fpAsientoNuevo', GUIONES, {busqueda: `?expediente=${datos.id}`,
            pagina: {funciones: funciones(), acceso: funciones().asientos_manuales},
            responder: servidor(() => ({estado: 200, datos: {asiento: {...datos, historial: []}}}))});
        await sinPendientes();
        assert.equal(!!p.$('[data-fp-etiquetas] [data-fp-sin-respaldo]'), marca, datos.estado);
        assert.equal(p.$('[data-fp-etiquetas] [data-estado]').textContent, A.estadoDe(datos));
    }
});

test('reversar desde el expediente confirmado: motivo y fecha con su clave; el error de la fecha va a su campo', async () => {
    let paso = 0;
    const p = pantalla('asiento_nuevo', 'fpAsientoNuevo', GUIONES, {busqueda: '?expediente=7',
        pagina: {funciones: funciones(), acceso: funciones().asientos_manuales},
        responder: servidor(pedido => {
            if (pedido.metodo === 'GET') return {estado: 200, datos: {asiento: {...CONFIRMADO, historial: []}}};
            paso++;
            return {estado: 400, datos: {error: 'El reverso no puede ser anterior al asiento que reversa (15/01/2026).', codigo: 'fecha_del_reverso'}};
        })});
    await sinPendientes();
    p.$('[data-fp-abrir-reverso]').click();
    const reverso = p.$('[data-fp-reverso]');
    assert.equal(reverso.hidden, false);
    escribir(reverso.motivo, 'Cuenta equivocada');
    escribir(reverso.fecha, '2026-01-01');
    reverso.despachar('submit');
    await sinPendientes();
    const envio = p.pedidos.find(x => x.metodo === 'POST');
    assert.equal(envio.ruta, 'diario/21/reversar/');
    assert.deepEqual([envio.cuerpo.motivo, envio.cuerpo.fecha], ['Cuenta equivocada', '2026-01-01']);
    assert.equal(reverso.fecha.getAttribute('aria-invalid'), 'true');
    assert.equal(reverso.motivo.value, 'Cuenta equivocada');
    assert.equal(paso, 1);
});

test('un 413 o la sesión caducada al guardar: aviso, sin perder lo escrito', async () => {
    let respuesta = {estado: 413, html: '<html>413</html>'};
    const p = pantalla('asiento_nuevo', 'fpAsientoNuevo', GUIONES, {pagina: {funciones: funciones(), acceso: funciones().asientos_manuales},
        responder: servidor(() => respuesta)});
    await sinPendientes();
    llenarCabecera(p, CABECERA);
    escribirFila(filas(p)[0], {cuenta: '1.1.02', debe: '100'});
    escribirFila(filas(p)[1], {cuenta: '3.1.01', haber: '100'});
    p.$('[data-fp-guardar]').click();
    await sinPendientes();
    assert.match(p.mensaje.textContent, /pesa más de lo que el servidor admite/);
    assert.equal(p.mensaje.querySelector('button'), null);
    respuesta = {estado: 200, html: '<html>Iniciar sesión</html>', redirigida: true};
    p.$('[data-fp-guardar]').click();
    await sinPendientes();
    assert.match(p.mensaje.textContent, /Vuelve a cargar la página/);
    assert.equal(p.$('[data-fp-borrador]').concepto.value, 'Aporte de capital');
    assert.equal(filas(p)[0].querySelector('[name="debe"]').value, '100');
    assert.equal(p.ventana.url, null);
});
